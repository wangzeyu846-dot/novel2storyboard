"""手算夹具验证分子、分母、覆盖和未知；不调用任何模型。"""

import json
from dataclasses import replace
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from novel2storyboard.observations.models import parse_event

PID = "11111111-1111-4111-8111-111111111111"
TIME = "2026-11-28T15:59:59Z"


def uid():
    return str(uuid4())


class Ledger:
    def __init__(self):
        self.events = []
        self.files = {}
        self.session = uid()

    def event(self, kind, **fields):
        event = parse_event(
            dict(
                schemaVersion=1,
                eventId=uid(),
                projectId=PID,
                occurredAt=TIME,
                producerVersion="0.1.0",
                source="desktop",
                recordingSessionId=self.session,
                eventType=kind,
                **fields,
            )
        )
        self.events.append(event)
        return event

    def generation(self, issues, *, requests=None, saved=True, shots=4, fallback=0, elapsed=2000.0):
        batch, gen = uid(), uid()
        self.event("batch_started", batchId=batch, jobId=uid(), trigger="run")
        unit = {"batchId": batch, "generationId": gen, "unitKey": "n5/E01", "node": "n5"}
        self.event("generation_started", **unit, trigger="run")
        attempts = []
        for i, issue in enumerate(issues):
            aid, lid = uid(), uid()
            attempts.append(aid)
            attempt = dict(
                **unit,
                contentAttemptId=aid,
                attemptIndex=i + 1,
                model="new-model.1",
                promptVersion=1,
            )
            self.event("content_attempt_started", **attempt)
            call = {"logicalCallId": lid, "contentAttemptId": aid}
            n = requests[i] if requests else 1
            self.event("logical_call_started", **call, startedAt=TIME)
            self.event(
                "logical_call_finished",
                **call,
                startedAt=TIME,
                finishedAt="2026-11-28T15:59:58Z",
                requestCount=n,
                networkRetryCount=max(n - 1, 0),
                elapsedMs=1000.0,
                outcome="returned" if issue is not None else "failed",
            )
            if issue is not None:
                name = f"n5__E01.{len(self.files) + 1:03d}.json"
                self.files[name] = json.dumps(
                    {
                        "kind": "call",
                        "node": "n5",
                        "model": "new-model.1",
                        "input_tokens": 10,
                        "output_tokens": 2,
                        "seconds": 0.2 * (len(self.files) + 1),
                        "cost": 0.000036,
                        "messages": ["禁止传出正文"],
                        "reply": "禁止传出回复",
                    }
                ).encode()
                self.event(
                    "response_recorded",
                    **call,
                    responseId=uid(),
                    legacyCall=name,
                    usageAvailable=True,
                    inputTokens=10,
                    outputTokens=2,
                    estimatedCost=0.000036,
                    currency="CNY",
                    priceSnapshot={"inputPerMillion": 2.0, "outputPerMillion": 8.0},
                    model="new-model.1",
                    executionMode="real",
                )
            self.event(
                "content_attempt_finished",
                **attempt,
                outcome="checked" if issue is not None else "unchecked",
                programRepaired=False if issue is not None else None,
                hardIssueCount=issue,
                softIssueCount=0 if issue is not None else None,
                problemCodes=["schema"] if issue else [],
            )
        repaired = bool(issues) and all(i is not None for i in issues)
        self.event(
            "generation_finished",
            **unit,
            outcome="saved" if saved else "failed",
            elapsedMs=elapsed,
            contentAttemptsStarted=len(issues),
            contentAttemptsFinished=len(issues),
            selectedContentAttemptId=attempts[-1] if attempts else None,
            repairFinished=repaired,
            exhausted=False if repaired else None,
            artifactSaved=saved,
            artifactRevision="a" * 64 if saved else None,
            fallbackUnitCount=int(fallback > 0) if saved else None,
            fallbackShotCount=fallback if saved else None,
            outputShotCount=shots if saved else None,
            fallbackReason=("upstream_placeholder" if not issues else "invalid_shots")
            if saved and fallback
            else "none"
            if saved
            else None,
        )
        self.event(
            "batch_finished",
            batchId=batch,
            outcome="completed" if saved else "failed",
            failureReason=None if saved else "model_failure",
        )
        return gen

    def author(self, action="save", changed=True, outcome="committed", finish=True):
        fields = {
            "operationId": uid(),
            "targetKind": "shot",
            "targetId": "E01-S01-K01",
            "action": action,
        }
        self.event("author_operation_started", **fields)
        if finish:
            return self.event(
                "author_operation_finished",
                **fields,
                outcome=outcome,
                hasContentChange=changed if outcome == "committed" else None,
            )

    def captured(self):
        from novel2storyboard.observations.legacy import parse_legacy
        from novel2storyboard.server.dashboard_models import CapturedProject

        return CapturedProject(
            project_id=PID,
            events=tuple(self.events),
            legacy=tuple(parse_legacy(name, data) for name, data in self.files.items()),
            observation_state="ok" if self.events else "unrecorded",
        )

    def report(self, **kwargs):
        from novel2storyboard.server.dashboard_stats import summarize

        return summarize(self.captured(), **kwargs)


def hand_ledger():
    ledger = Ledger()
    ledger.generation([0])
    ledger.generation([1, 0], requests=[3, 1], fallback=1, elapsed=8000.0)
    ledger.generation([], fallback=2, shots=2, elapsed=1000.0)
    ledger.generation([None], requests=[4], saved=False)
    ledger.generation([None], requests=[0], saved=False)
    responses = [e for e in ledger.events if e.event_type == "response_recorded"]
    second = responses[1].model_copy(
        update={"input_tokens": 20, "output_tokens": 4, "estimated_cost": 0.000072}
    )
    third = responses[2].model_copy(
        update={
            "usage_available": False,
            "input_tokens": None,
            "output_tokens": None,
            "estimated_cost": None,
        }
    )
    ledger.events = [
        second if e == responses[1] else third if e == responses[2] else e for e in ledger.events
    ]
    return ledger


def assert_metric(metric, value, numerator, denominator, known, unknown=0):
    assert metric.value == pytest.approx(value) if value is not None else metric.value is None
    assert (metric.numerator, metric.denominator, metric.known_count, metric.unknown_count) == (
        numerator,
        denominator,
        known,
        unknown,
    )


def test_hand_calculated_every_denominator_and_missing_usage():
    report = hand_ledger().report()
    metrics = report.recorded
    assert_metric(metrics["responses"], 3, 3, None, 3)
    assert_metric(metrics["input_tokens"], 30, 30, 3, 2, 1)
    assert_metric(metrics["output_tokens"], 6, 6, 3, 2, 1)
    assert_metric(metrics["estimated_cost"], 0.000108, 0.000108, 3, 2, 1)
    assert_metric(metrics["response_ms"], 400, 1200, 3, 3)
    assert_metric(metrics["generation_ms"], 11000 / 3, 11000, 3, 3)
    assert_metric(metrics["content_retries"], 1, 1, 2, 2)
    assert_metric(metrics["content_retry_rate"], 0.5, 1, 2, 2)
    assert_metric(metrics["first_pass_rate"], 0.5, 1, 2, 2)
    assert_metric(metrics["network_retries"], 5, 5, 4, 4)
    assert_metric(metrics["network_retry_rate"], 0.5, 2, 4, 4)
    assert_metric(metrics["logical_ms"], 1000, 4000, 4, 4)
    assert_metric(metrics["fallback_shots"], 3, 3, 10, 3)
    assert_metric(metrics["fallback_shot_rate"], 0.3, 3, 10, 3)
    assert_metric(metrics["fallback_generation_rate"], 2 / 3, 2, 3, 3)
    assert report.historical["responses"].value == 3
    assert not report.coverage.complete_history
    assert report.groups["node"]["n5"]["responses"].value == 3
    assert report.groups["model"]["new-model.1"]["responses"].value == 3
    assert "禁止传出" not in repr(report)


def test_no_record_and_no_denominator_are_never_zero_percent():
    report = Ledger().report()
    assert report.recorded["network_retry_rate"].value is None
    assert report.recorded["author_saves"].state == "unrecorded"
    ledger = Ledger()
    ledger.generation([], fallback=2, shots=2)
    report = ledger.report()
    assert report.recorded["first_pass_rate"].value is None
    assert report.recorded["first_pass_rate"].denominator == 0
    assert report.recorded["fallback_shot_rate"].value == 1


@pytest.mark.parametrize(
    "damage",
    [
        "batch_end",
        "attempt_end",
        "call_end",
        "session",
        "attempt_index",
        "count",
        "selection",
        "conflicting_end",
    ],
)
def test_incomplete_chain_is_unknown_and_not_spliced(damage):
    ledger = Ledger()
    bad = ledger.generation([1, 0])
    ledger.generation([0])
    indexes = [i for i, e in enumerate(ledger.events) if getattr(e, "generation_id", None) == bad]
    if damage == "batch_end":
        batch = ledger.events[indexes[0]].batch_id
        ledger.events = [
            e
            for e in ledger.events
            if not (e.event_type == "batch_finished" and e.batch_id == batch)
        ]
    elif damage in {"attempt_end", "call_end"}:
        kind = "content_attempt_finished" if damage == "attempt_end" else "logical_call_finished"
        ledger.events.pop(next(i for i, e in enumerate(ledger.events) if e.event_type == kind))
    else:
        i = next(
            i
            for i in indexes
            if ledger.events[i].event_type
            == (
                "content_attempt_finished"
                if damage in {"session", "attempt_index"}
                else "generation_finished"
            )
        )
        fields = {
            "session": {"recording_session_id": uid()},
            "attempt_index": {"attempt_index": 3},
            "count": {"content_attempts_started": 3},
            "selection": {"selected_content_attempt_id": uid()},
            "conflicting_end": {"elapsed_ms": 999.0},
        }[damage]
        altered = ledger.events[i].model_copy(update=fields)
        if damage == "conflicting_end":
            ledger.events.append(altered.model_copy(update={"event_id": uid()}))
        else:
            ledger.events[i] = altered
    result = ledger.report().recorded["first_pass_rate"]
    assert result.value == 1 and result.denominator == 1 and result.state == "partial"
    assert result.unknown_count >= 1


def test_failed_network_terminal_is_included_but_missing_terminal_unknown():
    ledger = hand_ledger()
    target = next(
        e for e in ledger.events if e.event_type == "logical_call_finished" and e.request_count == 4
    )
    ledger.events.remove(target)
    report = ledger.report()
    assert_metric(report.recorded["network_retry_rate"], 1 / 3, 1, 3, 3, 1)
    assert report.recorded["network_retry_rate"].state == "partial"


def test_summary_before_save_failure_still_counts_repair_only():
    ledger = Ledger()
    ledger.generation([0], saved=False)
    report = ledger.report()
    assert report.recorded["first_pass_rate"].value == 1
    assert report.recorded["generation_ms"].value is None
    assert report.recorded["fallback_shot_rate"].value is None


def test_author_only_recorded_operations_dedup_rejection_and_unknown():
    ledger = Ledger()
    finished = ledger.author()
    ledger.events.append(finished.model_copy(update={"event_id": uid()}))
    ledger.author(changed=False)
    ledger.author(outcome="failed")
    for action in ("handle", "delete", "approve", "reopen"):
        ledger.author(action, False)
    ledger.author(finish=False)
    report = ledger.report()
    for key in (
        "author_saves",
        "author_handles",
        "author_deletes",
        "author_approvals",
        "author_reopens",
    ):
        assert report.recorded[key].value == 1
    assert report.recorded["author_rejected"].value == 1
    assert report.recorded["author_unknown"].value == 1
    assert "未保存/被拒绝" in report.recorded["author_rejected"].note
    assert (
        "识别" in report.recorded["author_saves"].note
        and "已记录" in report.recorded["author_saves"].note
    )


def test_old_calls_summary_and_zero_usage_are_separate_no_batch_guess():
    ledger = Ledger()
    ledger.files = {
        "n1__ch01.001.json": json.dumps(
            {
                "kind": "call",
                "node": "n1",
                "model": "new",
                "input_tokens": 10,
                "output_tokens": 0,
                "cost": 0.1,
                "seconds": 0.2,
            }
        ).encode(),
        "n1__ch01.002.json": json.dumps(
            {
                "kind": "call",
                "node": "n1",
                "model": "new",
                "input_tokens": 0,
                "output_tokens": 20,
                "cost": 0.2,
                "seconds": 0.4,
            }
        ).encode(),
        "n1__ch01.003.json": json.dumps(
            {"kind": "summary", "cost": 0, "attempts": [[]], "exhausted": False, "warnings": []}
        ).encode(),
    }
    report = ledger.report()
    assert report.historical["responses"].value == 2
    assert (
        report.legacy["input_tokens"].value == 10
        and report.legacy["input_tokens"].unknown_count == 1
    )
    assert (
        report.legacy["output_tokens"].value == 20
        and report.legacy["output_tokens"].unknown_count == 1
    )
    assert (
        report.legacy["first_pass_rate"].numerator
        == report.legacy["first_pass_rate"].denominator
        == 1
    )
    assert report.legacy["content_retries"].value == 0
    assert report.coverage.undated_responses == 2
    assert all(row["responses"].value is None for row in report.trend.values())
    del ledger.files["n1__ch01.003.json"]
    assert ledger.report().legacy["first_pass_rate"].value is None
    assert ledger.report().legacy["first_pass_rate"].unknown_count is None


def test_summary_new_old_relationship_is_never_guessed():
    ledger = Ledger()
    ledger.generation([0])
    ledger.files["n5__E01.002.json"] = json.dumps(
        {"kind": "summary", "cost": 0, "attempts": [[]], "exhausted": False, "warnings": []}
    ).encode()
    report = ledger.report()
    assert report.recorded["first_pass_rate"].denominator == 1
    assert report.legacy["first_pass_rate"].denominator == 1
    assert "关系未知" in report.legacy["first_pass_rate"].note
    assert "first_pass_rate" not in report.historical


@pytest.mark.parametrize("mode", ["fixture", "simulated"])
def test_simulated_events_and_explicit_old_links_never_enter_real_statistics(mode):
    ledger = Ledger()
    ledger.generation([0])
    ledger.events = [
        e.model_copy(update={"source": "fixture"} if mode == "fixture" else {})
        for e in ledger.events
    ]
    ledger.events = [
        e.model_copy(update={"execution_mode": "simulated"})
        if e.event_type == "response_recorded"
        else e
        for e in ledger.events
    ]
    report = ledger.report()
    assert report.historical["responses"].value is None
    assert report.recorded["first_pass_rate"].value is None
    assert report.coverage.simulated_responses == 1


def test_response_conflict_and_duplicate_old_reference_do_not_double_count():
    ledger = Ledger()
    ledger.generation([0])
    response = next(e for e in ledger.events if e.event_type == "response_recorded")
    ledger.events.append(response.model_copy(update={"event_id": uid()}))
    assert ledger.report().historical["responses"].value == 1
    ledger.events.append(response.model_copy(update={"event_id": uid(), "response_id": uid()}))
    report = ledger.report()
    assert report.historical["responses"].value is None
    assert report.historical["responses"].state == "unknown"


def test_beijing_midnight_and_clock_rollback_use_monotonic_duration():
    ledger = Ledger()
    ledger.generation([0, 0])
    responses = [e for e in ledger.events if e.event_type == "response_recorded"]
    ledger.events = [
        e.model_copy(update={"occurred_at": "2026-11-28T16:00:00Z"}) if e == responses[1] else e
        for e in ledger.events
    ]
    report = ledger.report()
    assert {
        day: row["responses"].value
        for day, row in report.trend.items()
        if row["responses"].value is not None
    } == {
        "2026-11-28": 1,
        "2026-11-29": 1,
    }
    assert report.recorded["logical_ms"].value == 1000
    recent = ledger.report(period="last7Days", now=datetime(2026, 12, 5, tzinfo=UTC))
    assert [d for d, row in recent.trend.items() if row["responses"].value is not None] == [
        "2026-11-29"
    ]
    assert recent.recorded["responses"].value == 1


def test_aggregation_adds_numerators_and_denominators_not_percentages():
    from novel2storyboard.server.dashboard_stats import aggregate

    one, two = Ledger(), Ledger()
    one.generation([0])
    for _ in range(3):
        two.generation([1, 0])
    result = aggregate((one.report(), replace(two.report(), project_id=uid())))
    assert_metric(result.recorded["first_pass_rate"], 0.25, 1, 4, 4)


@pytest.mark.parametrize("damage", ["legacy_unit", "response_count", "price"])
def test_response_relationship_and_price_conflicts_are_not_trusted(damage):
    ledger = Ledger()
    ledger.generation([0])
    response = next(e for e in ledger.events if e.event_type == "response_recorded")
    if damage == "legacy_unit":
        ledger.events = [
            e.model_copy(update={"legacy_call": "n1__ch01.001.json"}) if e == response else e
            for e in ledger.events
        ]
    elif damage == "response_count":
        ledger.events.append(
            response.model_copy(
                update={"event_id": uid(), "response_id": uid(), "legacy_call": "n5__E01.002.json"}
            )
        )
    else:
        ledger.events = [
            e.model_copy(update={"estimated_cost": 9.0}) if e == response else e
            for e in ledger.events
        ]
    report = ledger.report()
    if damage == "price":
        assert report.recorded["responses"].value == 1
        assert report.recorded["estimated_cost"].value is None
        assert report.recorded["estimated_cost"].unknown_count == 1
    else:
        assert report.recorded["responses"].value is None
        assert report.recorded["responses"].state == "unknown"


def test_gap_is_unknown_event_quantity_not_invented_call_quantity():
    ledger = Ledger()
    ledger.generation([0])
    ledger.event("recording_gap", reason="storage_failure", droppedCount=15)
    report = ledger.report()
    assert report.recorded["responses"].value == 1
    assert report.recorded["responses"].unknown_count is None
    assert report.coverage.gap_events == 1
    assert report.recorded["network_retry_rate"].unknown_count is None


def test_old_fake_summaries_cannot_become_production_repair_statistics():
    ledger = Ledger()
    ledger.files = {
        "n1__ch01.001.json": json.dumps(
            {
                "kind": "call",
                "node": "n1",
                "model": "fake",
                "input_tokens": 10,
                "output_tokens": 20,
                "cost": 0.1,
                "seconds": 0.2,
            }
        ).encode(),
        "n1__ch01.002.json": json.dumps(
            {"kind": "summary", "cost": 0, "attempts": [[]], "exhausted": False, "warnings": []}
        ).encode(),
    }
    report = ledger.report()
    assert report.historical["responses"].value is None
    assert report.legacy["first_pass_rate"].value is None
    assert report.coverage.simulated_responses == 1


@pytest.mark.parametrize("bad", [True, -1, float("nan"), float("inf"), "99"])
def test_legacy_invalid_numbers_do_not_become_known_usage_or_duration(bad):
    ledger = Ledger()
    ledger.files["n1__ch01.001.json"] = json.dumps(
        {
            "kind": "call",
            "node": "n1",
            "model": "new",
            "input_tokens": bad,
            "output_tokens": bad,
            "cost": bad,
            "seconds": bad,
        }
    ).encode()
    report = ledger.report()
    assert report.legacy["responses"].value == 1
    for key in ("input_tokens", "output_tokens", "estimated_cost", "response_ms"):
        assert report.legacy[key].value is None and report.legacy[key].unknown_count == 1


def test_aggregate_busy_project_does_not_claim_group_or_day_complete():
    from novel2storyboard.server.dashboard_models import CapturedProject
    from novel2storyboard.server.dashboard_stats import aggregate, summarize

    ledger = Ledger()
    ledger.generation([0])
    broken = summarize(CapturedProject(uid(), state="unavailable", reason="busy"))
    report = aggregate((ledger.report(), broken))
    assert report.historical["responses"].value == 1
    assert report.historical["responses"].state == "partial"
    assert report.groups["node"]["n5"]["responses"].state == "partial"
    assert report.trend["2026-11-28"]["responses"].state == "partial"


def test_incomplete_author_has_only_its_action_unknown():
    ledger = Ledger()
    ledger.author("save")
    ledger.author("handle", finish=False)
    report = ledger.report()
    assert report.recorded["author_saves"].unknown_count == 0
    assert report.recorded["author_handles"].unknown_count == 1


def test_date_filter_is_consistent_inside_node_and_model_groups():
    ledger = Ledger()
    ledger.generation([0, 0])
    response = [e for e in ledger.events if e.event_type == "response_recorded"][1]
    ledger.events = [
        e.model_copy(update={"occurred_at": "2026-11-28T16:00:00Z"}) if e == response else e
        for e in ledger.events
    ]
    report = ledger.report(period="last7Days", now=datetime(2026, 12, 5, tzinfo=UTC))
    for dimension, key in [("node", "n5"), ("model", "new-model.1"), ("origin", "real")]:
        assert report.groups[dimension][key]["responses"].value == 1


@pytest.mark.parametrize("damage", ["count", "legacy_claim"])
def test_broken_generation_or_response_relation_excludes_network_denominator(damage):
    ledger = Ledger()
    ledger.generation([0])
    ledger.generation([0])
    if damage == "count":
        target = next(e for e in ledger.events if e.event_type == "generation_finished")
        ledger.events = [
            e.model_copy(update={"content_attempts_started": 2}) if e == target else e
            for e in ledger.events
        ]
        expected_known, expected_unknown = 1, 1
    else:
        first, second = [e for e in ledger.events if e.event_type == "response_recorded"]
        ledger.events = [
            e.model_copy(update={"legacy_call": first.legacy_call}) if e == second else e
            for e in ledger.events
        ]
        expected_known, expected_unknown = 0, 2
    report = ledger.report()
    for key in ("network_retry_rate", "first_pass_rate"):
        assert report.recorded[key].known_count == expected_known
        assert report.recorded[key].unknown_count == expected_unknown


def test_unfinished_n1_does_not_add_unknown_n5_fallback_samples():
    ledger = Ledger()
    ledger.generation([0])
    batch = uid()
    ledger.event("batch_started", batchId=batch, jobId=uid(), trigger="run")
    ledger.event(
        "generation_started",
        batchId=batch,
        generationId=uid(),
        unitKey="n1/ch01",
        node="n1",
        trigger="run",
    )
    ledger.event("batch_finished", batchId=batch, outcome="completed")
    report = ledger.report()
    assert report.recorded["fallback_shots"].unknown_count == 0
    assert report.recorded["fallback_shot_rate"].state == "ok"
    assert report.recorded["generation_ms"].unknown_count == 1


def test_corrupt_legacy_records_also_make_report_and_aggregate_partial():
    from novel2storyboard.server.dashboard_stats import aggregate

    ledger = Ledger()
    ledger.files["n1__ch01.001.json"] = b"{broken"
    report = ledger.report()
    assert report.state == "partial"
    assert aggregate((report,)).state == "partial"


def test_conflicting_response_dates_never_pick_a_day_by_input_order():
    ledger = Ledger()
    ledger.generation([0])
    response = next(e for e in ledger.events if e.event_type == "response_recorded")
    ledger.events.append(
        response.model_copy(update={"event_id": uid(), "occurred_at": "2026-11-28T16:00:00Z"})
    )
    first = ledger.report()
    ledger.events.reverse()
    second = ledger.report()
    assert first.trend == second.trend
    assert all(row["responses"].value is None for row in first.trend.values())
    assert first.recorded["responses"].state == second.recorded["responses"].state == "unknown"


def test_fixture_collision_cannot_restore_a_conflicting_production_chain():
    ledger = Ledger()
    ledger.generation([0])
    original = next(e for e in ledger.events if e.event_type == "response_recorded")
    ledger.events.append(
        original.model_copy(
            update={
                "event_id": uid(),
                "response_id": uid(),
                "source": "fixture",
                "execution_mode": "simulated",
            }
        )
    )
    report = ledger.report()
    assert report.recorded["responses"].value is None
    assert report.recorded["first_pass_rate"].value is None
    assert report.recorded["network_retry_rate"].value is None


def test_visible_record_range_compares_utc_instants_not_text():
    ledger = Ledger()
    ledger.author()
    first_count = len(ledger.events)
    ledger.author()
    ledger.events = [
        e
        if i < first_count
        else e.model_copy(update={"occurred_at": "2026-11-28T15:59:59.100000Z"})
        for i, e in enumerate(ledger.events)
    ]
    report = ledger.report()
    assert report.coverage.earliest_visible_at == TIME
    assert report.coverage.latest_visible_at == "2026-11-28T15:59:59.100000Z"


def test_same_generation_id_with_conflicting_source_is_unknown():
    ledger = Ledger()
    ledger.generation([0])
    start = next(e for e in ledger.events if e.event_type == "generation_started")
    ledger.events.append(start.model_copy(update={"event_id": uid(), "source": "fixture"}))
    report = ledger.report()
    assert report.recorded["first_pass_rate"].value is None
    assert report.recorded["generation_ms"].unknown_count == 1


def test_busy_first_project_cannot_change_ratio_calculation_to_sum():
    from novel2storyboard.server.dashboard_models import CapturedProject, Metric
    from novel2storyboard.server.dashboard_stats import aggregate, summarize

    busy = summarize(CapturedProject(uid(), state="unavailable", reason="busy"))
    good = summarize(
        CapturedProject(
            uid(),
            current={
                "needs_human_rate": Metric(
                    value=0.25,
                    numerator=1,
                    denominator=4,
                    known_count=4,
                    unknown_count=0,
                    state="ok",
                    unit="比例",
                    calculation="ratio",
                )
            },
        )
    )
    result = aggregate((busy, good)).current["needs_human_rate"]
    assert result.value == 0.25 and result.calculation == "ratio" and result.unit == "比例"
    assert result.state == "partial"


def test_failed_call_cannot_claim_checked_content_or_complete_generation():
    ledger = Ledger()
    ledger.generation([0])
    ledger.events = [
        e.model_copy(update={"outcome": "failed"}) if e.event_type == "logical_call_finished" else e
        for e in ledger.events
        if e.event_type != "response_recorded"
    ]
    report = ledger.report()
    for key in ("first_pass_rate", "generation_ms", "network_retry_rate"):
        assert report.recorded[key].value is None and report.recorded[key].unknown_count == 1


@pytest.mark.parametrize(
    "parent,metric", [("logical_call", "network_retry_rate"), ("generation", "generation_ms")]
)
def test_orphan_child_references_keep_missing_parents_unknown(parent, metric):
    ledger = Ledger()
    ledger.generation([0])
    ledger.events = [e for e in ledger.events if not e.event_type.startswith(parent + "_")]
    report = ledger.report()
    assert report.recorded[metric].state == "unknown"
    assert report.recorded[metric].unknown_count == 1
    assert report.recorded[metric].value is None
    if parent == "generation":
        assert report.groups["node"]["n5"]["generation_ms"].unknown_count == 1


def test_unattributed_gap_is_retained_in_each_aggregate_group():
    from novel2storyboard.server.dashboard_models import CapturedProject
    from novel2storyboard.server.dashboard_stats import aggregate, summarize

    ledger = Ledger()
    ledger.generation([0])
    damaged = summarize(CapturedProject(uid(), invalid_records=1, observation_state="partial"))
    report = aggregate((ledger.report(), damaged))
    for dim, key in [("model", "new-model.1"), ("node", "n5"), ("origin", "real")]:
        metric = report.groups[dim][key]["responses"]
        assert metric.value == 1 and metric.state == "partial" and metric.unknown_count is None


def test_unrepresentable_local_date_is_unknown_not_a_query_failure():
    ledger = Ledger()
    ledger.generation([0])
    ledger.events = [
        e.model_copy(update={"occurred_at": "9999-12-31T23:59:59Z"})
        if e.event_type == "response_recorded"
        else e
        for e in ledger.events
    ]
    report = ledger.report()
    assert report.recorded["responses"].value == 1
    assert report.coverage.undated_responses == 1
    assert report.legacy["responses"].value is None
    assert all(row["responses"].value is None for row in report.trend.values())
    recent = ledger.report(period="last7Days", now=datetime(2026, 11, 28, tzinfo=UTC))
    assert recent.recorded["responses"].value is None


def test_all_trend_combines_reliable_empty_day_and_counts_unknown_projects():
    from novel2storyboard.server.dashboard_models import CapturedProject
    from novel2storyboard.server.dashboard_stats import aggregate, summarize

    now = datetime(2026, 11, 29, tzinfo=UTC)
    active, quiet = Ledger(), Ledger()
    active.generation([0])
    quiet.author()
    quiet.events = [
        e.model_copy(update={"occurred_at": f"2026-11-{d}T08:00:00Z"})
        for d, e in zip((27, 29), quiet.events, strict=True)
    ]
    first, second = active.report(now=now), quiet.report(now=now)
    clean = aggregate((first, second))
    assert clean.trend["2026-11-28"]["responses"].value == 1
    assert clean.trend["2026-11-28"]["responses"].state == "ok"
    assert clean.trend_unknown_projects["2026-11-28"] == 0
    assert second.trend["2026-11-28"]["estimated_cost"].value == 0
    assert second.trend["2026-11-28"]["estimated_cost"].denominator is None
    assert second.trend["2026-11-28"]["response_ms"].value is None

    quiet.event("recording_gap", reason="storage_failure", droppedCount=2)
    never = summarize(CapturedProject(uid()), now=now)
    busy = summarize(CapturedProject(uid(), state="unavailable", reason="busy"), now=now)
    mixed = aggregate((first, quiet.report(now=now), never, busy))
    assert mixed.trend["2026-11-28"]["responses"].value == 1
    assert mixed.trend["2026-11-28"]["responses"].state == "partial"
    assert mixed.trend_unknown_projects["2026-11-28"] == 3
    assert mixed.trend_unknown_projects["2026-11-29"] == 3
    assert mixed.trend["2026-11-29"]["responses"].value == 0
    amount = mixed.trend["2026-11-29"]["estimated_cost"]
    assert (amount.value, amount.denominator, amount.state) == (0, None, "partial")
    assert mixed.trend["2026-11-23"]["responses"].value is None
    assert mixed.trend_unknown_projects["2026-11-23"] == 4


def test_undated_count_and_cost_across_filtered_responses_and_groups():
    from novel2storyboard.server.dashboard_stats import aggregate

    ledger = Ledger()
    ledger.generation([0])
    raw = json.loads(next(iter(ledger.files.values())))
    ledger.files["n5__E01.002.json"] = json.dumps(dict(raw, cost=2.0)).encode()
    now = datetime(2026, 11, 29, tzinfo=UTC)
    all_time = ledger.report(now=now)
    assert all_time.selected_responses == all_time.historical
    assert {m.state for m in all_time.selected_responses.values()} == {"ok"}
    assert all_time.selected_responses["responses"].value == 2
    recent = ledger.report(period="last7Days", now=now)
    assert recent.coverage.undated_responses == 1
    assert recent.undated_cost.value == 2
    assert recent.undated_cost.source == "旧记录，来源与日期未知"
    assert recent.groups["model"]["new-model.1"]["responses"].source.startswith("历史累计")
    for table in (recent.selected_responses, recent.groups["model"]["new-model.1"]):
        for name in ("responses", "estimated_cost", "input_tokens", "output_tokens", "response_ms"):
            assert table[name].state == "partial" and table[name].unknown_count == 1
        assert table["responses"].value == 1
        assert table["estimated_cost"].value == pytest.approx(0.000036)
    ledger.events = []
    old = ledger.report(period="last7Days", now=now)
    assert old.selected_responses["responses"].value is None
    assert old.selected_responses["responses"].state == "partial"
    assert old.trend_unknown_projects["2026-11-28"] == 1
    assert aggregate((old,)).selected_responses["responses"].state == "partial"
    assert aggregate((recent, old)).undated_cost.value == pytest.approx(4.000036)


def test_reliable_empty_seven_day_window_keeps_zero_amount_without_ratio_denominator():
    from novel2storyboard.server.dashboard_models import CapturedProject
    from novel2storyboard.server.dashboard_stats import aggregate, summarize

    ledger = Ledger()
    ledger.author()
    ledger.events = [
        e.model_copy(update={"occurred_at": f"2026-11-{d}T08:00:00Z"})
        for e, d in zip(ledger.events, (22, 30), strict=True)
    ]
    now = datetime(2026, 11, 29, tzinfo=UTC)
    report = ledger.report(now=now, period="last7Days")
    assert report.trend_days == tuple(f"2026-11-{d}" for d in range(23, 30))
    assert (
        aggregate((report,), now=now).trend_days
        == aggregate((), now=now).trend_days
        == report.trend_days
    )
    for amount in [report.undated_cost, report.selected_responses["estimated_cost"]]:
        assert (amount.value, amount.denominator, amount.state, amount.unknown_count) == (
            0,
            None,
            "ok",
            0,
        )
    assert report.selected_responses["responses"].value == 0
    assert report.selected_responses["response_ms"].value is None
    assert (report.recorded["author_saves"].value, report.recorded["author_saves"].state) == (
        0,
        "ok",
    )
    short = ledger.report(now=datetime(2026, 12, 14, tzinfo=UTC), period="last7Days")
    assert short.recorded["author_saves"].value is None
    busy = summarize(CapturedProject(uid(), state="unavailable"), now=now, period="last7Days")
    combined = aggregate((busy, report), now=now).selected_responses["estimated_cost"]
    assert (combined.value, combined.denominator, combined.state) == (0, None, "partial")


def test_credential_like_model_names_share_unknown_group_without_losing_responses():
    ledger = Ledger()
    ledger.generation([0])
    ledger.events = [
        e.model_copy(update={"model": "sk-fixture-test"}) if hasattr(e, "model") else e
        for e in ledger.events
    ]
    raw = json.loads(next(iter(ledger.files.values())))
    ledger.files["n5__E01.002.json"] = json.dumps(dict(raw, model="akiafixture")).encode()
    report = ledger.report()
    assert set(report.groups["model"]) == {"unknown"}
    assert (
        report.groups["model"]["unknown"]["responses"].value
        == report.historical["responses"].value
        == 2
    )


@pytest.mark.parametrize(
    ("kind", "state"),
    [
        ("never", "unrecorded"),
        ("old", "unrecorded"),
        ("busy", "unavailable"),
        ("gap", "unknown"),
        ("invalid", "unknown"),
    ],
)
def test_daily_trend_retains_reason_for_missing_dates_and_known_zero_amount(kind, state):
    from novel2storyboard.server.dashboard_models import CapturedProject
    from novel2storyboard.server.dashboard_stats import aggregate, summarize

    now = datetime(2026, 11, 28, tzinfo=UTC)
    ledger = Ledger()
    if kind == "old":
        ledger.generation([0])
        ledger.events = []
    elif kind == "gap":
        ledger.event("recording_gap", reason="storage_failure", droppedCount=1)
    capture = ledger.captured()
    if kind == "busy":
        capture = CapturedProject(uid(), state="unavailable", reason="busy")
    elif kind == "invalid":
        capture = replace(capture, invalid_records=1)
    report = summarize(capture, now=now)
    for result in (report, aggregate((report,), now=now)):
        for key in ("responses", "estimated_cost"):
            metric = result.trend["2026-11-28"][key]
            assert (metric.state, metric.value) == (state, None)
        assert result.trend_unknown_projects["2026-11-28"] == 1
    healthy = Ledger()
    healthy.generation([0])
    healthy.events = [
        event.model_copy(update={"estimated_cost": 0.0, "input_tokens": 0, "output_tokens": 0})
        if event.event_type == "response_recorded"
        else event
        for event in healthy.events
    ]
    mixed = aggregate((report, healthy.report(now=now)), now=now)
    costs = mixed.trend["2026-11-28"]["estimated_cost"]
    assert (costs.value, costs.state, costs.known_count, costs.denominator) == (0, "partial", 1, 1)
    assert mixed.trend["2026-11-28"]["responses"].value == 1
    assert mixed.trend["2026-11-28"]["responses"].state == "partial"
    assert mixed.trend_unknown_projects["2026-11-28"] == 1


@pytest.mark.parametrize("period", ["all", "last7Days"])
def test_selected_responses_advertise_the_actual_record_sources(period):
    ledger = Ledger()
    ledger.generation([0])
    now = datetime(2026, 11, 28, tzinfo=UTC)

    def check(expected):
        result = ledger.report(now=now, period=period)
        assert all(item.source == expected for item in result.selected_responses.values())
        assert result.historical["responses"].source.startswith("历史累计")

    check("新观察")
    ledger.files["n5__E01.002.json"] = next(iter(ledger.files.values()))
    check("历史累计：新记录与来源未知旧记录，显式关联去重")
    ledger.events = []
    check("旧记录，来源与日期未知")
    assert ledger.report(now=now, period=period).recorded["author_saves"].value is None
