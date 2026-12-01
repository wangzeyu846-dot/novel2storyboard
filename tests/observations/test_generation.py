"""以真实流水线和假模型验证保存事实、费用及批次隔离。"""

import json

import pytest

from novel2storyboard.pipeline.llm import FakeLLM
from novel2storyboard.pipeline.review import confirm_review1
from novel2storyboard.pipeline.runner import rerun, run


def test_summary_does_not_claim_saved_after_write_failure(
    fresh_store, config, full_replies, recording, captured, monkeypatch
):
    original = fresh_store.write

    def fail(key, *args, **kwargs):
        if key == "n1/ch01":
            raise OSError("保存失败")
        return original(key, *args, **kwargs)

    monkeypatch.setattr(fresh_store, "write", fail)
    llm = FakeLLM(full_replies())
    with pytest.raises(OSError), recording():
        run(fresh_store, llm, config, approve_cost=lambda _: True)
    records = [json.loads(p.read_text()) for p in (fresh_store.root / "calls").glob("*.json")]
    assert {r["kind"] for r in records} == {"call", "summary"} and len(llm.calls) == 1
    (generation,) = captured("generation_finished")
    assert generation.outcome == "failed" and generation.repair_finished
    assert not generation.artifact_saved and generation.fallback_unit_count is None
    assert captured("batch_finished")[0].failure_reason == "save_failure"


def test_budget_after_response_keeps_only_one_bill_and_unchecked_attempt(
    fresh_store, config, full_replies, recording, captured
):
    llm = FakeLLM(full_replies())
    config = config.model_copy(update={"max_cost_per_run": 0.00000001})
    with recording() as batch:
        report = run(fresh_store, llm, config, approve_cost=lambda _: True)
        batch.finish("failed")
    assert report.ran == [] and len(llm.calls) == 1
    calls = list((fresh_store.root / "calls").glob("*.json"))
    assert len(calls) == 1 and json.loads(calls[0].read_text())["kind"] == "call"
    (response,) = captured("response_recorded")
    assert fresh_store.total_cost() == response.estimated_cost > 0
    assert response.legacy_call == calls[0].name
    assert captured("content_attempt_finished")[0].outcome == "unchecked"
    assert captured("batch_finished")[0].failure_reason == "budget_limit"


def test_zero_call_fallback_is_counted_only_after_formal_save(
    staged_store, config, full_replies, source, recording, captured
):
    assert confirm_review1(staged_store, source, config).ok
    replies = full_replies()
    replies["n4"] = ["坏的"] * 3 + replies["n4"][1:]
    replies["n5"] = replies["n5"][1:]
    llm = FakeLLM(replies)
    with recording() as batch:
        assert run(staged_store, llm, config, approve_cost=lambda _: True).stopped_at == "review2"
        batch.finish("completed")
    saved = {e.unit_key: e for e in captured("generation_finished")}
    zero = saved["n5/E01"]
    assert zero.outcome == "saved" and zero.content_attempts_started == 0
    assert zero.content_attempts_finished == 0 and zero.exhausted is None
    assert zero.repair_finished is False and zero.selected_content_attempt_id is None
    assert zero.fallback_unit_count == 1 and zero.fallback_reason == "upstream_placeholder"
    assert zero.fallback_shot_count == zero.output_shot_count > 0
    assert len(llm.calls) == 5 and len(captured("response_recorded")) == 5


@pytest.mark.parametrize(
    "field,value", [("shot_size", "特写"), ("character", "C99"), ("duration_sec", 100)]
)
def test_partial_fallback_counts_final_shots_once(
    field, value, finished, config, reply_data, recording, captured
):
    store, _ = finished
    reply = reply_data("n5_E01")
    shot = reply["scenes"][0]["shots"][1]
    if field == "character":
        shot["characters"][0]["character_id"] = value
    else:
        shot[field] = value
    llm = FakeLLM({"n5": [json.dumps(reply, ensure_ascii=False)] * 3})
    with recording() as batch:
        assert rerun(store, "n5/E01", llm, config, approve_cost=lambda _: True).ran == ["n5/E01"]
        batch.finish("completed")
    (generation,) = captured("generation_finished")
    assert (
        generation.fallback_unit_count,
        generation.fallback_shot_count,
        generation.output_shot_count,
    ) == (1, 1, 9)
    assert generation.fallback_reason == "invalid_shots" and len(llm.calls) == 3
    assert generation.artifact_revision == store.state("n5/E01").written_fingerprint
    last = max(captured("content_attempt_finished"), key=lambda e: e.attempt_index)
    assert generation.selected_content_attempt_id == last.content_attempt_id
    expected = {"character": "reference", "shot_size": "schema", "duration_sec": "duration"}
    assert expected[field] in last.problem_codes


def test_pristine_success_formal_failure_has_no_saved_facts(
    finished, config, reply_text, recording, captured, monkeypatch
):
    store, _ = finished
    original = store.write

    def fail(key, *args, **kwargs):
        if key == "n5/E01":
            raise OSError("正式保存失败")
        return original(key, *args, **kwargs)

    monkeypatch.setattr(store, "write", fail)
    llm = FakeLLM({"n5": [reply_text("n5_E01")]})
    with pytest.raises(OSError), recording():
        rerun(store, "n5/E01", llm, config, approve_cost=lambda _: True)
    (generation,) = captured("generation_finished")
    assert generation.outcome == "failed" and generation.artifact_revision is None
    assert generation.fallback_shot_count is None and len(llm.calls) == 1


def test_skipped_units_and_default_recorder_create_no_generation(
    finished, config, recording, captured, tmp_path
):
    store, llm = finished
    assert not (tmp_path / "observations").exists()
    with recording() as batch:
        assert run(store, llm, config, approve_cost=lambda _: True).ran == []
        batch.finish("completed")
    assert len(llm.calls) == 9 and captured("generation_started") == []


def test_recorder_faults_cannot_repeat_requests_or_change_cost(
    fresh_store, config, full_replies, recording, monkeypatch
):
    from novel2storyboard.observations.writer import ObservationWriter

    def fail(*args):
        raise RuntimeError("仅观察故障")

    monkeypatch.setattr(ObservationWriter, "record", fail)
    llm = FakeLLM(full_replies())
    with recording() as batch:
        result = run(fresh_store, llm, config, approve_cost=lambda _: True)
        batch.finish("completed")
    assert result.stopped_at == "review1" and len(result.ran) == len(llm.calls) == 5
    calls = [json.loads(p.read_text()) for p in (fresh_store.root / "calls").glob("*.json")]
    assert len(calls) == 10 and fresh_store.total_cost() == sum(c["cost"] for c in calls)


def test_interruption_leaves_unknown_then_new_ids_on_next_batch(
    fresh_store, config, reply_text, recording, captured, monkeypatch
):
    class Interrupted(BaseException):
        pass

    original = fresh_store.record_call

    def interrupt(key, data):
        name = original(key, data)
        if data["kind"] == "call":
            raise Interrupted()
        return name

    monkeypatch.setattr(fresh_store, "record_call", interrupt)
    llm = FakeLLM({"n1": [reply_text("n1_ch01")] * 2})
    with pytest.raises(Interrupted), recording():
        rerun(fresh_store, "n1/ch01", llm, config, approve_cost=lambda _: True)
    assert captured("batch_finished") == captured("generation_finished") == []
    monkeypatch.setattr(fresh_store, "record_call", original)
    with recording() as batch:
        rerun(fresh_store, "n1/ch01", llm, config, approve_cost=lambda _: True)
        batch.finish("completed")
    for kind, field in [
        ("batch_started", "batch_id"),
        ("generation_started", "generation_id"),
        ("content_attempt_started", "content_attempt_id"),
        ("logical_call_started", "logical_call_id"),
    ]:
        assert len({getattr(e, field) for e in captured(kind)}) == 2
    (response,) = captured("response_recorded")
    assert response.legacy_call == "n1__ch01.002.json" and len(llm.calls) == 2


def test_program_duration_fix_is_recorded_without_counting_fallback(
    finished, config, reply_data, recording, captured
):
    store, _ = finished
    reply = reply_data("n5_E01")
    reply["scenes"][0]["shots"][1]["duration_sec"] = 1.0
    llm = FakeLLM({"n5": [json.dumps(reply, ensure_ascii=False)]})
    with recording() as batch:
        assert rerun(store, "n5/E01", llm, config, approve_cost=lambda _: True).ran == ["n5/E01"]
        batch.finish("completed")
    assert captured("content_attempt_finished")[0].program_repaired is True
    assert captured("generation_finished")[0].fallback_unit_count == 0
    assert len(llm.calls) == 1
