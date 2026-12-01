"""观察上下文的候选选择、中断、并发与故障隔离。"""

import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest

from novel2storyboard.pipeline.llm import FakeLLM
from novel2storyboard.pipeline.runner import rerun, run


def test_soft_retry_exhaustion_selects_earlier_candidate_without_fallback(
    fresh_store, config, recording, captured
):
    from pydantic import BaseModel

    from novel2storyboard.observations.generation import observe_generation
    from novel2storyboard.pipeline.repair import CheckResult, NodeSpec, run_with_repair
    from novel2storyboard.schema.common import ValidationIssue

    class Draft(BaseModel):
        value: int

    def hard(draft, context):
        return CheckResult(
            issues=[ValidationIssue("small", "", "不能记录的正文")] if draft.value < 10 else []
        )

    def soft(draft, context):
        return [ValidationIssue("odd", "", "不能记录的正文")] if draft.value % 2 else []

    spec = NodeSpec("n1", Draft, hard, soft_check=soft)
    llm = FakeLLM({"n1": ['{"value": 21}', '{"value": 23}', '{"value": 1}']})
    with recording() as batch, observe_generation("n1/ch01"):
        outcome = run_with_repair(spec, None, "测试提示", "测试输入", llm, config)
        fresh_store.write("n1/ch01", outcome.draft, input_fingerprint="隔离输入")
        batch.finish("completed")
    assert outcome.draft.value == 23 and not outcome.exhausted and len(llm.calls) == 3
    attempts = sorted(captured("content_attempt_finished"), key=lambda e: e.attempt_index)
    (generation,) = captured("generation_finished")
    assert generation.exhausted is False and generation.fallback_unit_count == 0
    assert generation.selected_content_attempt_id == attempts[1].content_attempt_id
    assert [a.soft_issue_count for a in attempts] == [1, 1, 1]
    assert all(a.problem_codes == ["other_known"] for a in attempts)


def test_generation_and_another_source_write_concurrently_without_dropping(
    tmp_path,
    project_id,
    fresh_store,
    config,
    reply_text,
    recording,
    captured,
    event_data,
    monkeypatch,
):
    from novel2storyboard.observations import files
    from novel2storyboard.observations.writer import ObservationWriter

    barrier = Barrier(2)
    original = files.publish

    def publish(parent, name, content):
        if json.loads(content)["eventType"] == "batch_started":
            barrier.wait(timeout=5)
        return original(parent, name, content)

    monkeypatch.setattr(files, "publish", publish)
    llm = FakeLLM({"n1": [reply_text("n1_ch01")]})

    def generate():
        with recording() as batch:
            result = rerun(fresh_store, "n1/ch01", llm, config, approve_cost=lambda _: True)
            batch.finish("completed")
            return result, batch.incomplete

    def other_source():
        writer = ObservationWriter(tmp_path, project_id)
        return writer.record(event_data("batch_started", source="desktop", eventId=str(uuid4())))

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.submit(generate), pool.submit(other_source)
        result, incomplete = first.result()
        assert second.result().status == "stored"
    assert result.ran == ["n1/ch01"] and len(llm.calls) == 1 and not incomplete
    assert len(captured("batch_started")) == 2 and len(captured("generation_finished")) == 1
    assert len(captured("response_recorded")) == 1 and captured("recording_gap") == []


def test_interrupt_inside_request_leaves_call_result_unknown(
    fresh_store, config, recording, captured, network_client
):
    class Interrupted(BaseException):
        pass

    network = network_client([Interrupted()])
    with pytest.raises(Interrupted), recording():
        run(fresh_store, network.client, config, approve_cost=lambda _: True)
    assert network.requests == 1 and len(captured("logical_call_started")) == 1
    for kind in (
        "logical_call_finished",
        "content_attempt_finished",
        "generation_finished",
        "batch_finished",
    ):
        assert captured(kind) == []


def test_done_notification_failure_does_not_erase_saved_fact(
    fresh_store, config, full_replies, recording, captured
):
    def fail(key, phase):
        if phase == "done":
            raise OSError("旧任务通知失败")

    llm = FakeLLM(full_replies())
    with pytest.raises(OSError), recording():
        run(fresh_store, llm, config, approve_cost=lambda _: True, on_progress=fail)
    (generation,) = captured("generation_finished")
    assert generation.artifact_saved and generation.outcome == "saved"
    assert len(llm.calls) == 1 and captured("batch_finished")[0].outcome == "failed"


def test_legacy_call_write_failure_still_propagates_without_second_request(
    fresh_store, config, full_replies, recording, captured, monkeypatch
):
    def fail(*args):
        raise OSError("原记账失败")

    monkeypatch.setattr(fresh_store, "record_call", fail)
    llm = FakeLLM(full_replies())
    with pytest.raises(OSError), recording():
        run(fresh_store, llm, config, approve_cost=lambda _: True)
    assert len(llm.calls) == 1 and fresh_store.total_cost() == 0
    assert captured("response_recorded") == []
    assert captured("logical_call_finished")[0].outcome == "returned"
    assert captured("content_attempt_finished")[0].outcome == "unchecked"


@pytest.mark.parametrize("name", ["", "A-model", "a/b", "a b", "a_1", "x" * 65, "sk-secret\n"])
def test_model_name_format_has_no_unrestricted_extension(api, event_data, name):
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        api.models.parse_event(event_data("content_attempt_started", model=name))


def test_no_observation_body_or_exception_leaks(
    fresh_store, config, full_replies, recording, captured, events_dir
):
    llm = FakeLLM(full_replies())
    with recording() as batch:
        run(fresh_store, llm, config, approve_cost=lambda _: True)
        batch.finish("completed")
    assert len(captured("response_recorded")) == 5
    payload = "".join(p.read_text() for p in events_dir.glob("*.json"))
    for forbidden in ("messages", "reply", "api_key", "base_url", "林晚", "system", "content"):
        assert f'"{forbidden}"' not in payload
    assert "\\u6797\\u665a" not in payload


def test_first_event_failure_sets_session_incomplete(recording, monkeypatch):
    from novel2storyboard.observations.writer import ObservationWriter

    monkeypatch.setattr(ObservationWriter, "record", lambda *_: (_ for _ in ()).throw(OSError()))
    with recording() as batch:
        assert batch.incomplete


def test_broken_client_before_request_does_not_count_request(
    fresh_store, config, recording, captured, network_client
):
    network = network_client([])
    network.client._make_client = lambda *_: object()
    with recording() as batch:
        assert run(fresh_store, network.client, config, approve_cost=lambda _: True).ran == []
        batch.finish("failed")
    (call,) = captured("logical_call_finished")
    assert network.requests == call.request_count == 0


def test_lost_saved_observation_stays_unknown_instead_of_business_failure(
    fresh_store, config, full_replies, recording, captured, monkeypatch
):
    monkeypatch.setattr("novel2storyboard.observations.generation.artifact_saved", lambda *_: None)
    llm = FakeLLM(full_replies())
    with recording() as batch:
        report = run(fresh_store, llm, config, approve_cost=lambda _: True)
        batch.finish("completed")
    assert len(report.ran) == len(llm.calls) == 5 and batch.incomplete
    assert len(captured("generation_started")) == 5
    assert captured("generation_finished") == []


def test_prompt_version_tracks_loaded_prompt_during_retries(
    fresh_store, config, reply_text, recording, captured, tmp_path, monkeypatch
):
    from novel2storyboard.pipeline import repair

    initial_version, _ = repair.load_prompt("n1")
    prompts = tmp_path / "prompts"
    prompts.mkdir()
    path = prompts / "n1.md"
    path.write_text((repair.PROMPTS_DIR / "n1.md").read_text())
    monkeypatch.setattr(repair, "PROMPTS_DIR", prompts)
    llm = FakeLLM({"n1": ["坏的", reply_text("n1_ch01")]})
    original = llm.complete

    def complete(node, messages):
        response = original(node, messages)
        path.write_text("<!-- version: 999 -->\n另一个尚未加载的模板")
        return response

    llm.complete = complete
    with recording() as batch:
        rerun(fresh_store, "n1/ch01", llm, config, approve_cost=lambda _: True)
        batch.finish("completed")
    assert len(llm.calls) == 2
    assert {e.prompt_version for e in captured("content_attempt_started")} == {initial_version}


def test_usage_metadata_does_not_read_dynamic_values_twice(
    fresh_store, config, reply_text, recording, captured, network_client
):
    class Usage:
        def __init__(self):
            self.accesses = {"prompt_tokens": 0, "completion_tokens": 0}

        def __getattr__(self, name):
            self.accesses[name] += 1
            if self.accesses[name] > 1:
                raise RuntimeError("动态属性不能读取两遍")
            return 10

    network = network_client([reply_text("n1_ch01")])
    original = network.create
    usage = Usage()

    def create(**kwargs):
        response = original(**kwargs)
        response.usage = usage
        return response

    network.create = create
    with recording() as batch:
        assert rerun(
            fresh_store, "n1/ch01", network.client, config, approve_cost=lambda _: True
        ).ran == ["n1/ch01"]
        batch.finish("completed")
    assert network.requests == 1 and captured("response_recorded")[0].usage_available
    assert set(usage.accesses.values()) == {1}


def test_terminal_event_failure_marks_its_batch_after_context_reset(recording, monkeypatch):
    from types import SimpleNamespace

    from novel2storyboard.observations.writer import ObservationWriter

    original = ObservationWriter.record

    def fail_terminal(self, event):
        if event["eventType"] == "batch_finished":
            raise OSError("仅末事件写失败")
        return original(self, event)

    monkeypatch.setattr(ObservationWriter, "record", fail_terminal)
    with recording() as batch:
        assert not batch.incomplete
    batch.finish_job(lambda: SimpleNamespace(state="finished"))
    assert batch.incomplete
