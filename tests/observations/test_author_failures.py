"""观察失败与业务事务隔离，历史只由实际桌面操作产生。"""

import os
from pathlib import Path

import pytest

from novel2storyboard.observations.reader import read_events
from novel2storyboard.pipeline.episode_io import load_episode
from novel2storyboard.server.errors import ServiceError


def business_bytes(root):
    return {
        p.relative_to(root): p.read_bytes()
        for p in root.rglob("*")
        if p.is_file() and "observations" not in p.relative_to(root).parts
    }


def save(c, level):
    if level == 1:
        from novel2storyboard.server.review1_models import UpdateDecision

        return c.one.edit(
            c.pid,
            UpdateDecision(
                kind="updateDecision",
                plot_point_id="P01-01",
                decision="keep",
                merged_into=None,
                reason="作者修改理由",
            ),
        )
    return c.two.edit(
        c.pid, "E01", c.shot.shot_id, c.values.model_copy(update={"summary": "作者已保存的内容"})
    )


@pytest.mark.parametrize("level", [1, 2])
def test_rollback_has_no_committed(author_case, author_events, monkeypatch, level):
    c = author_case
    before = business_bytes(c.projects.root)
    replace, failed = os.replace, False

    def fail(source, target):
        nonlocal failed
        if Path(target) == c.projects.index.path and not failed:
            failed = True
            raise OSError("模拟业务整组提交失败")
        return replace(source, target)

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(OSError, match="业务整组提交失败"):
        save(c, level)
    assert failed and business_bytes(c.projects.root) == before
    assert [(e.outcome, e.has_content_change) for e in author_events()] == [("failed", None)]


@pytest.mark.parametrize("level", [1, 2])
@pytest.mark.parametrize("failure", ["start", "finish", "setup", "comparison"])
def test_observation_failure_never_rolls_back_saved_content(
    author_case, monkeypatch, level, failure
):
    from novel2storyboard.observations import author
    from novel2storyboard.observations.writer import ObservationWriter

    original = ObservationWriter.record

    def fail_record(self, event):
        if event["eventType"] == (
            "author_operation_started" if failure == "start" else "author_operation_finished"
        ):
            raise OSError("观察磁盘故障，不得传播正文或异常")
        return original(self, event)

    def fail(*args, **kwargs):
        raise OSError("模拟附加观察故障")

    if failure == "setup":
        monkeypatch.setattr(author, "ObservationWriter", fail)
    elif failure == "comparison":
        monkeypatch.setattr(author, "compare", fail)
    else:
        monkeypatch.setattr(ObservationWriter, "record", fail_record)
    save(author_case, level)
    if level == 1:
        assert "作者修改理由" in author_case.store.read_text("n3/plan_draft")
    else:
        assert "作者已保存的内容" in author_case.store.read_text("n5/E01")
    assert author_case.projects.list()[0].project_id == author_case.pid


@pytest.mark.parametrize("level", [1, 2])
def test_notification_failure_still_records_committed(
    author_case, author_events, monkeypatch, level
):
    def fail(*args):
        raise OSError("快照通知失败")

    monkeypatch.setattr(author_case.snapshots, "publish_locked", fail)
    save(author_case, level)
    assert author_events()[0].outcome == "committed"


@pytest.mark.parametrize(
    "operation", ["edit1", "approve1", "edit2", "handle", "delete", "approve2"]
)
def test_example_read_only_creates_no_events(author_case, operation):
    c = author_case
    c.pid = "example-webnovel"
    actions = {
        "edit1": lambda: save(c, 1),
        "edit2": lambda: save(c, 2),
        "approve1": lambda: c.one.approve(c.pid),
        "approve2": lambda: c.two.approve(c.pid, "E01"),
        "handle": lambda: c.two.handle(c.pid, "E01", c.shot.shot_id),
        "delete": lambda: c.two.delete(c.pid, "E01", c.shot.shot_id),
    }
    with pytest.raises(ServiceError) as error:
        actions[operation]()
    assert error.value.status_code == 403
    assert not (c.projects.root / "observations").exists()


def test_external_edit_and_read_do_not_invent_author_history(author_case, edit_json):
    c = author_case
    edit_json(
        c.store,
        "n5/E01",
        lambda doc: doc["episode"]["scenes"][0]["shots"][0].update(summary="外部直接修改"),
    )
    c.snapshots.episode(c.pid, "E01")
    c.snapshots.review1(c.pid)
    assert read_events(c.projects.root, c.pid).state == "unrecorded"
    assert not (c.projects.root / "observations").exists()


def test_regeneration_keeps_previous_events(author_case, author_events, config, full_replies):
    from uuid import uuid4

    from novel2storyboard.observations.context import record_batch
    from novel2storyboard.pipeline.llm import FakeLLM
    from novel2storyboard.pipeline.runner import rerun

    c = author_case
    save(c, 2)
    before = {e.event_id: e for e in author_events()}
    with record_batch(c.projects.root, c.pid, str(uuid4()), "rerun", source="fixture"):
        rerun(
            c.store,
            "n5/E01",
            FakeLLM(full_replies()),
            config,
            approve_cost=lambda _: True,
            force=True,
        )
    assert {e.event_id: e for e in author_events()} == before
    assert "作者已保存的内容" not in c.store.read_text("n5/E01")


def test_actual_saved_values_not_request_determine_change(author_case, author_events):
    c = author_case
    values = c.values.model_copy(update={"dialogues": [*c.values.dialogues, "超出旧数量的台词"]})
    c.two.edit(c.pid, "E01", c.shot.shot_id, values)
    assert author_events()[0].has_content_change is False
    assert "超出旧数量的台词" not in load_episode(c.store, "n5/E01").model_dump_json()


@pytest.mark.parametrize("level", [1, 2])
def test_process_interruption_keeps_unknown_terminal(
    author_case, author_events, monkeypatch, level
):
    from novel2storyboard.server import review1_service, review2_service

    module = review1_service if level == 1 else review2_service

    def interrupt(*args):
        raise KeyboardInterrupt

    monkeypatch.setattr(module, "write_bundle", interrupt)
    with pytest.raises(KeyboardInterrupt):
        save(author_case, level)
    assert len(author_events("author_operation_started")) == 1
    assert author_events() == []


@pytest.mark.parametrize("level", [1, 2])
def test_invalid_business_operation_records_failure_not_content(author_case, author_events, level):
    c = author_case
    before = business_bytes(c.projects.root)
    with pytest.raises(ServiceError):
        if level == 1:
            from novel2storyboard.server.review1_models import UpdateDecision

            c.one.edit(
                c.pid,
                UpdateDecision(
                    kind="updateDecision", plot_point_id="P01-99", decision="keep", merged_into=None
                ),
            )
        else:
            c.two.edit(c.pid, "E01", "E01-S01-K99", c.values)
    assert business_bytes(c.projects.root) == before
    assert [(e.outcome, e.has_content_change) for e in author_events()] == [("failed", None)]


@pytest.mark.parametrize("action", ["edit", "handle", "delete"])
def test_ungenerated_episode_still_records_known_failed_operation(author_case, action):
    from novel2storyboard.server.models import AdaptationParameters

    c = author_case
    preview = c.projects.preview("第一章 尚未生成\n这是新的隔离测试正文。")
    project = c.projects.create("待生成作品", preview.preview_id, AdaptationParameters())
    before = business_bytes(c.projects.root)
    with pytest.raises(ServiceError) as error:
        args = (project.project_id, "E01", "E01-S01-K01")
        if action == "edit":
            args += (c.values,)
        getattr(c.two, action)(*args)
    assert error.value.status_code == 409
    assert error.value.issues[0].code == "missing_artifact"
    assert business_bytes(c.projects.root) == before
    observed = read_events(c.projects.root, project.project_id)
    assert observed.state == "ok"
    assert len(observed.events) == 2
    assert len({e.operation_id for e in observed.events}) == 1
    finished = next(e for e in observed.events if e.event_type == "author_operation_finished")
    assert finished.outcome == "failed" and finished.has_content_change is None
    assert finished.action == ("save" if action == "edit" else action)


def test_unknown_initial_content_never_fabricates_committed(tmp_path, project_id):
    from novel2storyboard.observations.author import observe_author
    from novel2storyboard.observations.author_content import Comparison

    reads = 0

    def read():
        nonlocal reads
        reads += 1
        if reads == 1:
            raise OSError("初值读取故障")
        return "新内容的内存指纹"

    with observe_author(
        tmp_path,
        project_id,
        lambda: Comparison("shot", "E01-S01-K01", "save", read),
        source="fixture",
    ) as operation:
        operation.prepare()
        operation.committed()
    observed = read_events(tmp_path, project_id)
    assert observed.state == "ok"
    assert [e.event_type for e in observed.events] == ["author_operation_started"]
    assert operation.incomplete
