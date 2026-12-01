import json

import pytest
from pydantic import Field

from novel2storyboard.pipeline.store import ArtifactError, RunStore, Status, fingerprint
from novel2storyboard.schema.common import StrictModel


class Note(StrictModel):
    title: str
    tags: list[str] = Field(default_factory=list)


def test_fingerprint_ignores_key_order_but_not_values():
    assert fingerprint({"a": 1, "b": [1, 2]}) == fingerprint({"b": [1, 2], "a": 1})
    assert fingerprint({"a": 1}) != fingerprint({"a": 2})
    assert fingerprint(Note(title="甲")) == fingerprint({"title": "甲", "tags": []})


def test_write_then_read_roundtrip_and_state(tmp_path):
    store = RunStore(tmp_path)
    note = Note(title="第一章", tags=["主线"])
    store.write("n1/ch01", note, input_fingerprint="abc", warnings=["有一段没覆盖"])
    assert store.exists("n1/ch01") and not store.exists("n1/ch02")
    assert store.read("n1/ch01", Note) == note
    state = store.state("n1/ch01")
    assert state.status == Status.DONE
    assert state.input_fingerprint == "abc"
    assert state.written_fingerprint == fingerprint(note)
    assert state.warnings == ["有一段没覆盖"]
    assert not store.is_modified("n1/ch01")
    assert "第一章" in (tmp_path / "n1" / "ch01.json").read_text(encoding="utf-8")


def test_unknown_key_has_pending_state(tmp_path):
    assert RunStore(tmp_path).state("n5/E09").status == Status.PENDING


def test_is_modified_detects_hand_edit_but_not_reformatting(tmp_path):
    store = RunStore(tmp_path)
    store.write("n2/bible_draft", Note(title="原样"), input_fingerprint="x")
    path = tmp_path / "n2" / "bible_draft.json"
    path.write_text(json.dumps(json.loads(path.read_text(encoding="utf-8"))), encoding="utf-8")
    assert not store.is_modified("n2/bible_draft")  # 只是换了排版
    path.write_text('{"title": "改过", "tags": []}', encoding="utf-8")
    assert store.is_modified("n2/bible_draft")
    path.write_text("{坏掉了", encoding="utf-8")
    assert store.is_modified("n2/bible_draft")


def test_stale_flag_is_independent_of_status(tmp_path):
    store = RunStore(tmp_path)
    store.write("n5/E01", Note(title="分镜"), input_fingerprint="x", status=Status.APPROVED)
    store.mark_stale("n5/E01", "设定库改了")
    state = store.state("n5/E01")
    assert state.status == Status.APPROVED and state.stale_reason == "设定库改了"
    store.clear_stale("n5/E01")
    assert store.state("n5/E01").stale_reason is None
    assert store.state("n5/E01").status == Status.APPROVED


def test_rewriting_clears_stale_and_failure(tmp_path):
    store = RunStore(tmp_path)
    store.set_status("n3/plan_draft", Status.FAILED, failure="网络不通")
    assert store.state("n3/plan_draft").failure == "网络不通"
    store.mark_stale("n3/plan_draft", "上游变了")
    store.write("n3/plan_draft", Note(title="计划"), input_fingerprint="x", degraded=True)
    state = store.state("n3/plan_draft")
    assert (state.status, state.failure, state.stale_reason) == (Status.DONE, None, None)
    assert state.degraded is True


def test_corrupt_or_missing_artifact_raises_chinese_error(tmp_path):
    store = RunStore(tmp_path)
    with pytest.raises(ArtifactError, match="不存在"):
        store.read("n1/ch01", Note)
    store.write("n1/ch01", Note(title="甲"), input_fingerprint="x")
    (tmp_path / "n1" / "ch01.json").write_text('{"tags": []}', encoding="utf-8")
    with pytest.raises(ArtifactError, match="title") as exc_info:
        store.read("n1/ch01", Note)
    assert exc_info.value.issues[0].code == "missing_field"


def test_total_cost_sums_call_records(tmp_path):
    store = RunStore(tmp_path)
    assert store.total_cost() == 0
    store.record_call("n1/ch01", {"cost": 0.25, "attempt": 1})
    store.record_call("n1/ch01", {"cost": 0.5, "attempt": 2})
    store.record_call("n5/E01", {"cost": 1.0, "attempt": 1})
    assert store.total_cost() == 1.75
    assert len(list((tmp_path / "calls").glob("*.json"))) == 3


def test_state_survives_reopen_and_keys_are_listed(tmp_path):
    RunStore(tmp_path).write("n1/ch02", Note(title="乙"), input_fingerprint="x")
    RunStore(tmp_path).write("n1/ch01", Note(title="甲"), input_fingerprint="y")
    store = RunStore(tmp_path)
    assert store.state("n1/ch02").input_fingerprint == "x"
    assert store.keys("n1/") == ["n1/ch01", "n1/ch02"]
    assert store.keys("n5/") == []


def test_no_temp_files_left_behind(tmp_path):
    store = RunStore(tmp_path)
    store.write("source", Note(title="原文"), input_fingerprint="x")
    assert not list(tmp_path.rglob("*.tmp"))
