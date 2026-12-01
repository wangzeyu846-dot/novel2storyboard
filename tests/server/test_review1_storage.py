"""审核变更先留内存，发布失败时整组恢复，不改变生成与人工修改语义。"""

import json
import os
from pathlib import Path

import pytest
from pydantic import TypeAdapter

from novel2storyboard.pipeline.gates import review1_is_current
from novel2storyboard.pipeline.nodes.n1_understand import ChapterUnderstanding
from novel2storyboard.pipeline.nodes.n2_bible import BibleDraft
from novel2storyboard.pipeline.nodes.n3_plan import EpisodePlan
from novel2storyboard.pipeline.review import confirm_review1
from novel2storyboard.pipeline.staleness import refresh_staleness
from novel2storyboard.pipeline.store import BIBLE, BIBLE_DRAFT, PLAN, PLAN_DRAFT, POINTS, Status
from novel2storyboard.schema import StoryBible
from novel2storyboard.server.draft_edits import DraftValidationError, edit_draft
from novel2storyboard.server.review1_changes import apply_review1_change
from novel2storyboard.server.review1_models import Review1Change
from novel2storyboard.server.storage import write_bundle


def buffer_for(store):
    from novel2storyboard.server.review1_store import Review1WriteStore

    return Review1WriteStore(store)


def change_appearance(buffer, text="作者确认的新外貌"):
    assert (
        edit_draft(
            buffer, BIBLE_DRAFT, BibleDraft, lambda d: setattr(d.characters[0], "appearance", text)
        )
        is None
    )


def publication(service, buffer):
    changes = buffer.changes()
    index = json.loads(service.index.path.read_bytes())
    index["projects"][0]["updated_at"] = "2026-11-23T10:00:00+08:00"
    return {**changes, service.index.path: json.dumps(index, ensure_ascii=False).encode()}


def test_review1_buffer_never_writes_before_commit(review1_storage_case, storage_bytes):
    service, store = review1_storage_case
    before = storage_bytes(service.root)
    prior = store.state(BIBLE_DRAFT)
    buffer = buffer_for(store)
    assert buffer.changes() == {}
    change_appearance(buffer)
    assert buffer.read(BIBLE_DRAFT, BibleDraft).characters[0].appearance == "作者确认的新外貌"
    assert buffer.is_modified(BIBLE_DRAFT)
    assert buffer.state(BIBLE_DRAFT) == prior
    assert set(buffer.changes()) == {store.path(BIBLE_DRAFT)}
    assert buffer.total_cost() == store.total_cost()
    assert storage_bytes(service.root) == before
    write_bundle(service.root, publication(service, buffer))
    assert store.read(BIBLE_DRAFT, BibleDraft).characters[0].appearance == "作者确认的新外貌"
    assert store.state(BIBLE_DRAFT) == prior
    assert not review1_is_current(store)


def test_confirmation_publishes_official_files_and_state_together(
    review1_storage_case, storage_bytes, source, config
):
    service, store = review1_storage_case
    before = storage_bytes(service.root)
    buffer = buffer_for(store)
    change_appearance(buffer)
    assert confirm_review1(buffer, source, config).ok
    assert review1_is_current(buffer)
    assert storage_bytes(service.root) == before
    changes = publication(service, buffer)
    assert store.path(BIBLE) in changes
    if not store.exists(PLAN):
        assert {store.path(PLAN), store.path(POINTS)} <= changes.keys()
    assert store.root / "state.json" in changes
    write_bundle(service.root, changes)
    assert storage_bytes(service.root) == {
        **before,
        **{p.relative_to(service.root): data for p, data in changes.items()},
    }
    assert store.read(BIBLE, StoryBible).characters[0].appearance == "作者确认的新外貌"
    assert review1_is_current(store)
    for key in (BIBLE, POINTS, PLAN, BIBLE_DRAFT, PLAN_DRAFT, "n1/ch01"):
        assert store.state(key).status == Status.APPROVED
    assert service.list()[0].updated_at == "2026-11-23T10:00:00+08:00"


def test_state_only_refresh_is_buffered_without_touching_outputs(
    finished, source, config, storage_bytes
):
    store, _ = finished
    before = storage_bytes(store.root)
    buffer = buffer_for(store)
    changed = config.model_copy(
        update={"targets": config.targets.model_copy(update={"shots": (4, 8)})}
    )
    assert refresh_staleness(buffer, source, changed)
    changes = buffer.changes()
    assert set(changes) == {store.root / "state.json"}
    assert json.loads(next(iter(changes.values())))["n5/E01"]["stale_reason"]
    assert storage_bytes(store.root) == before


@pytest.mark.parametrize("empty", ["chapter", "episode"])
def test_rejected_linked_delete_leaves_all_files_unchanged(
    review1_storage_case, storage_bytes, edit_json, source, empty
):
    service, store = review1_storage_case
    if empty == "chapter":
        edit_json(store, "n1/ch01", lambda d: d.update(plot_points=[d["plot_points"][2]]))
    else:
        edit_json(store, PLAN_DRAFT, lambda d: d["episodes"][0].update(plot_point_ids=["P01-03"]))
    before = storage_bytes(service.root)
    buffer = buffer_for(store)
    request = TypeAdapter(Review1Change).validate_python(
        {"kind": "deletePlotPoint", "chapter": 1, "plotPointId": "P01-03"}
    )
    with pytest.raises(DraftValidationError):
        apply_review1_change(buffer, source, request)
    assert buffer.changes() == {}
    assert storage_bytes(service.root) == before


def test_linked_delete_publishes_only_chapter_and_plan(review1_storage_case, storage_bytes, source):
    service, store = review1_storage_case
    before = storage_bytes(service.root)
    buffer = buffer_for(store)
    request = TypeAdapter(Review1Change).validate_python(
        {"kind": "deletePlotPoint", "chapter": 1, "plotPointId": "P01-03"}
    )
    apply_review1_change(buffer, source, request)
    changes = buffer.changes()
    assert set(changes) == {store.path("n1/ch01"), store.path(PLAN_DRAFT)}
    assert storage_bytes(service.root) == before
    write_bundle(service.root, changes)
    assert "P01-03" not in {
        p.plot_point_id for p in store.read("n1/ch01", ChapterUnderstanding).plot_points
    }
    plan = store.read(PLAN_DRAFT, EpisodePlan)
    assert "P01-03" not in {d.plot_point_id for d in plan.decisions}
    assert all("P01-03" not in e.plot_point_ids for e in plan.episodes)
    assert plan.decisions[0].merged_into == "P01-03"
    assert storage_bytes(service.root) == {
        **before,
        **{p.relative_to(service.root): data for p, data in changes.items()},
    }


def test_rejected_confirmation_exports_no_changes(
    review1_storage_case, source, config, storage_bytes, edit_json
):
    service, store = review1_storage_case
    edit_json(store, BIBLE_DRAFT, lambda d: d["characters"][0].update(appearance="【待人工补充】"))
    before = storage_bytes(service.root)
    buffer = buffer_for(store)
    result = confirm_review1(buffer, source, config)
    assert not result.ok and "placeholder" in {i.code for i in result.issues}
    assert buffer.changes() == {}
    assert storage_bytes(service.root) == before


@pytest.mark.parametrize("operation", ["confirm", "delete"])
def test_second_file_failure_restores_entire_group(
    review1_storage_case, storage_bytes, source, config, monkeypatch, operation
):
    service, store = review1_storage_case
    before = storage_bytes(service.root)
    buffer = buffer_for(store)
    if operation == "confirm":
        change_appearance(buffer)
        assert confirm_review1(buffer, source, config).ok
    else:
        request = TypeAdapter(Review1Change).validate_python(
            {"kind": "deletePlotPoint", "chapter": 1, "plotPointId": "P01-03"}
        )
        apply_review1_change(buffer, source, request)
    changes = publication(service, buffer)
    second = list(changes)[1]
    replace, failed = os.replace, False

    def fail_once(source_path, target):
        nonlocal failed
        if Path(target) == second and not failed:
            failed = True
            raise OSError("模拟第二个文件替换失败")
        replace(source_path, target)

    monkeypatch.setattr(os, "replace", fail_once)
    with pytest.raises(OSError, match="第二个文件"):
        write_bundle(service.root, changes)
    assert failed
    assert storage_bytes(service.root) == before
