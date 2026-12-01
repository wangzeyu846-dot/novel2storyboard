"""逻辑调用只汇总实际请求；所有网络均为隔离替身。"""

import json
from threading import Event

import pytest

from novel2storyboard.pipeline.runner import run


def test_two_network_failures_then_success_keep_original_stop_boundary(
    fresh_store, config, reply_text, recording, captured, network_client
):
    stop = Event()
    network = network_client(
        [ConnectionError("故障"), ConnectionError("故障"), reply_text("n1_ch01")],
        sleep_hook=stop.set,
    )
    with recording() as batch:
        report = run(
            fresh_store,
            network.client,
            config,
            approve_cost=lambda _: True,
            should_cancel=stop.is_set,
        )
        batch.finish("cancelled")
    assert report.stopped_at == "cancelled" and report.ran == ["n1/ch01"]
    assert network.requests == 3 and network.sleeps == [1, 2]
    (call,) = captured("logical_call_finished")
    assert (call.request_count, call.network_retry_count, call.outcome) == (3, 2, "returned")
    assert call.elapsed_ms == 3750
    legacy = json.loads(next((fresh_store.root / "calls").glob("*.001.json")).read_text())
    assert legacy["seconds"] == 0.25
    assert captured("generation_finished")[0].artifact_saved
    assert not captured("network_attempt")


def test_final_network_failure_records_counts_without_response(
    fresh_store, config, recording, captured, network_client
):
    network = network_client([ConnectionError("不落盘的异常全文")] * 4)
    with recording() as batch:
        report = run(fresh_store, network.client, config, approve_cost=lambda _: True)
        batch.finish("failed")
    assert report.ran == [] and network.requests == 4 and network.sleeps == [1, 2, 4]
    (call,) = captured("logical_call_finished")
    assert (call.request_count, call.network_retry_count, call.outcome) == (4, 3, "failed")
    assert call.elapsed_ms == 8000
    assert captured("response_recorded") == []
    assert captured("content_attempt_finished")[0].outcome == "unchecked"
    assert captured("batch_finished")[0].failure_reason == "model_failure"
    assert fresh_store.total_cost() == 0


def test_missing_usage_is_unknown_but_legacy_zeros_remain(
    fresh_store, config, recording, captured, network_client, reply_text
):
    stop = Event()
    network = network_client([reply_text("n1_ch01")], usage=False)
    with recording() as batch:
        run(
            fresh_store,
            network.client,
            config,
            approve_cost=lambda _: True,
            on_progress=lambda key, phase: stop.set() if phase == "done" else None,
            should_cancel=stop.is_set,
        )
        batch.finish("cancelled")
    (response,) = captured("response_recorded")
    assert response.usage_available is False
    assert response.input_tokens is response.output_tokens is response.estimated_cost is None
    assert network.requests == 1 and fresh_store.total_cost() == 0


def test_content_retries_are_separate_from_network_retries(
    fresh_store, config, recording, captured, network_client, reply_text
):
    stop = Event()
    network = network_client([ConnectionError(), "坏的", reply_text("n1_ch01")])
    with recording() as batch:
        run(
            fresh_store,
            network.client,
            config,
            approve_cost=lambda _: True,
            on_progress=lambda key, phase: stop.set() if phase == "done" else None,
            should_cancel=stop.is_set,
        )
        batch.finish("cancelled")
    calls = captured("logical_call_finished")
    assert sorted((e.request_count, e.network_retry_count) for e in calls) == [(1, 0), (2, 1)]
    attempts = sorted(captured("content_attempt_finished"), key=lambda e: e.attempt_index)
    assert len(attempts) == 2 and attempts[0].hard_issue_count > 0
    assert attempts[0].problem_codes == ["parse"]
    assert attempts[1].hard_issue_count == 0 and network.requests == 3
    assert captured("generation_finished")[0].content_attempts_finished == 2


@pytest.mark.parametrize(
    "name,expected",
    [("future-model-7.2", "future-model-7.2"), ("https://private/model", "unknown")],
)
def test_configured_model_name_is_preserved_if_safe(
    name, expected, fresh_store, config, recording, captured, reply_text
):
    from novel2storyboard.pipeline.llm import FakeLLM
    from novel2storyboard.pipeline.runner import rerun

    changed = config.model_copy(deep=True)
    changed.models[changed.nodes["n1"].model].name = name
    llm = FakeLLM({"n1": [reply_text("n1_ch01")]})
    with recording() as batch:
        report = rerun(fresh_store, "n1/ch01", llm, changed, approve_cost=lambda _: True)
        batch.finish("completed")
    assert report.ran == ["n1/ch01"] and len(llm.calls) == 1
    assert captured("content_attempt_started")[0].model == expected
    (response,) = captured("response_recorded")
    assert response.model == expected and response.execution_mode == "simulated"


def test_pre_request_failure_has_zero_actual_requests(
    fresh_store, config, recording, captured, network_client
):
    network = network_client([])
    network.client._make_client = lambda *_: (_ for _ in ()).throw(ValueError("准备失败"))
    with pytest.raises(ValueError), recording():
        run(fresh_store, network.client, config, approve_cost=lambda _: True)
    (call,) = captured("logical_call_finished")
    assert call.request_count == call.network_retry_count == 0 and call.outcome == "failed"
    assert network.requests == 0


def test_budget_blocks_next_content_attempt_before_another_actual_request(
    fresh_store, config, recording, captured, network_client
):
    price = config.model_for("n1")
    config = config.model_copy(
        update={"max_cost_per_run": (10 * price.input_price + 20 * price.output_price) / 1_000_000}
    )
    network = network_client(["坏的"], selected_config=config)
    with recording() as batch:
        assert run(fresh_store, network.client, config, approve_cost=lambda _: True).ran == []
        batch.finish("failed")
    assert network.requests == 1 and len(captured("logical_call_started")) == 1
    attempts = sorted(captured("content_attempt_finished"), key=lambda e: e.attempt_index)
    assert [e.outcome for e in attempts] == ["checked", "unchecked"]
    assert fresh_store.total_cost() == config.max_cost_per_run
