"""作品占用语义不变，独立记录器并发写入且同一操作不重复完成。"""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from uuid import uuid4

import pytest

from novel2storyboard.observations.reader import read_events
from novel2storyboard.server.errors import ServiceError


def test_duplicate_operation_completion_does_not_duplicate_events(tmp_path, project_id):
    from novel2storyboard.observations.author import observe_author
    from novel2storyboard.observations.author_content import Comparison

    with observe_author(
        tmp_path,
        project_id,
        lambda: Comparison("shot", "E01-S01-K01", "save", lambda: "摘要指纹"),
        source="fixture",
    ) as operation:
        operation.prepare()
        operation.committed()
        operation.committed()
    result = read_events(tmp_path, project_id)
    assert result.state == "ok" and len(result.events) == 2
    assert len({e.operation_id for e in result.events}) == 1
    assert sum(e.event_type == "author_operation_finished" for e in result.events) == 1


@pytest.mark.parametrize("level", [1, 2])
def test_competing_author_write_keeps_busy_behavior(author_case, author_events, monkeypatch, level):
    from novel2storyboard.server import review1_service, review2_service
    from novel2storyboard.server.review1_models import UpdateDecision

    c = author_case
    module = review1_service if level == 1 else review2_service
    original = module.write_bundle
    entered, release = Event(), Event()

    def hold(*args, **kwargs):
        entered.set()
        assert release.wait(5)
        return original(*args, **kwargs)

    monkeypatch.setattr(module, "write_bundle", hold)

    def save():
        if level == 1:
            return c.one.edit(
                c.pid,
                UpdateDecision(
                    kind="updateDecision", plot_point_id="P01-01", decision="keep", merged_into=None
                ),
            )
        return c.two.edit(c.pid, "E01", c.shot.shot_id, c.values)

    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(save)
        try:
            assert entered.wait(5)
            with pytest.raises(ServiceError) as error:
                save()
            assert error.value.issues[0].code == "project_busy"
        finally:
            release.set()
        pending.result()
    assert len(author_events()) == 1
    assert author_events()[0].outcome == "committed"


def test_generation_and_author_use_independent_writers_without_loss(
    author_case, author_events, monkeypatch
):
    from novel2storyboard.observations import files
    from novel2storyboard.observations.context import record_batch
    from novel2storyboard.observations.writer import ObservationWriter

    c = author_case
    barrier = Barrier(2)
    writers = []
    original = ObservationWriter.record

    def record(self, event):
        if event["eventType"] in {"batch_started", "author_operation_started"}:
            writers.append(self)
        return original(self, event)

    monkeypatch.setattr(ObservationWriter, "record", record)
    publish = files.publish

    def simultaneous(*args):
        barrier.wait(5)
        return publish(*args)

    monkeypatch.setattr(files, "publish", simultaneous)

    def generation():
        with record_batch(c.projects.root, c.pid, str(uuid4()), "run", source="fixture") as batch:
            batch.finish("completed")

    with ThreadPoolExecutor(max_workers=2) as pool:
        generating = pool.submit(generation)
        editing = pool.submit(c.two.edit, c.pid, "E01", c.shot.shot_id, c.values)
        generating.result()
        editing.result()
    assert len(writers) == 2 and writers[0] is not writers[1]
    result = read_events(c.projects.root, c.pid)
    assert result.state == "ok"
    assert sorted(e.event_type for e in result.events) == [
        "author_operation_finished",
        "author_operation_started",
        "batch_finished",
        "batch_started",
    ]
    assert len(author_events()) == 1
    assert not list(c.projects.root.rglob("*.tmp"))


@pytest.mark.parametrize("level", [1, 2])
def test_events_remain_inside_project_and_index_lock(author_case, monkeypatch, level):
    from novel2storyboard.observations.writer import ObservationWriter
    from novel2storyboard.server.review1_models import UpdateDecision

    c = author_case
    original = ObservationWriter.record
    phases = []

    def record(self, event):
        with c.projects.access.read(c.pid) as readable:
            assert not readable
        assert c.projects.index.lock._is_owned()
        phases.append(event["eventType"])
        return original(self, event)

    monkeypatch.setattr(ObservationWriter, "record", record)
    if level == 1:
        c.one.edit(
            c.pid,
            UpdateDecision(
                kind="updateDecision", plot_point_id="P01-01", decision="keep", merged_into=None
            ),
        )
    else:
        c.two.edit(c.pid, "E01", c.shot.shot_id, c.values)
    assert phases == ["author_operation_started", "author_operation_finished"]
