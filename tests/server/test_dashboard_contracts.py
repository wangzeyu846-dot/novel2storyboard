"""冻结看板 DTO 的单位、覆盖和读数口径。输入均为隔离假数据。"""

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import get_args
from uuid import uuid4

import pytest
from pydantic import ValidationError

from novel2storyboard.observations.legacy import parse_legacy
from novel2storyboard.observations.models import parse_event
from novel2storyboard.server import dashboard_contracts as contract
from novel2storyboard.server.dashboard_dto import evaluation_dashboard, project_dashboard
from novel2storyboard.server.dashboard_evaluation import (
    PROGRAM_KEYS,
    SCORE_KEYS,
    DashboardEvaluationService,
    EvaluationGroup,
    EvaluationIdentity,
    EvaluationMetric,
    EvaluationRead,
    EvaluationSnapshot,
    SnapshotSource,
)
from novel2storyboard.server.dashboard_models import (
    AllReports,
    CapturedProject,
    Coverage,
    Metric,
    ProjectReport,
)
from novel2storyboard.server.dashboard_stats import aggregate, summarize

AT = "2026-11-28T03:00:00+00:00"
ID = "10000000-0000-4000-a000-000000000001"


def test_project_percent_is_scaled_once_and_keeps_counts():
    metric = Metric(0.25, "比例", 1, 4, 4, None, "partial", "本次只读作品快照", "四集可读", "ratio")
    report = ProjectReport(ID, current={"approval_rate": metric}, captured_at=AT)
    dto = project_dashboard(report, "all")
    item = dto.current[0]
    assert dto.scope == "project" and dto.project_id == ID and dto.captured_at == AT
    assert (item.value, item.unit, item.numerator, item.denominator) == (25, "percent", 1, 4)
    assert item.known_count == 4 and item.unknown_count is None and item.source == "current"
    assert dto.model_dump()["recordingSince"] is None


def test_metric_keys_include_complete_evaluation_vocabulary_and_reject_arbitrary_strings():
    assert {
        v for table in (PROGRAM_KEYS, SCORE_KEYS) for keys in table.values() for v in keys
    } <= set(get_args(contract.DashboardMetricKey))
    data = {
        "key": "responses",
        "label": "响应",
        "state": "ok",
        "unit": "count",
        "source": "recorded",
        "numerator": 0,
        "denominator": None,
        "value": 0,
        "knownCount": 0,
        "unknownCount": None,
        "note": "说明",
    }
    for key in ("key", "state", "unit", "source"):
        with pytest.raises(ValidationError):
            contract.DashboardMetric.model_validate({**data, key: "任意值"})
    with pytest.raises(ValidationError):
        contract.DashboardMetric.model_validate({**data, "denominator": 0})


def test_zero_denominator_null_only_no_invented_source_counts_for_unavailable_project():
    bad = ProjectReport(ID, state="unavailable", reason="busy", captured_at=AT)
    data = project_dashboard(bad, "last7Days")
    assert data.reason == "busy" and data.message == "作品正在生成或保存，请稍后刷新"
    assert data.date_unknown_count is None and data.coverage.invalid_records is None
    assert data.unavailable_projects[0].project_id == ID
    assert data.coverage.available_projects == 0
    current = {m.key: m for m in data.current}
    for key, unit in (
        ("needs_human", "shot"),
        ("approval_rate", "percent"),
        ("planned_episodes", "episode"),
    ):
        assert current[key].state == "unavailable" and current[key].value is None
        assert current[key].unknown_count is None and current[key].unit == unit
        assert current[key].note == data.message


def test_all_reports_retains_known_unavailable_project_and_separate_example():
    missing = ProjectReport(ID, state="unavailable", reason="not_found", captured_at=AT)
    example = ProjectReport("example-webnovel", is_example=True, captured_at=AT)
    aggregate = ProjectReport(
        "aggregate",
        coverage=Coverage(project_count=1, unavailable_projects=1),
        state="unavailable",
        captured_at=AT,
    )
    dto = project_dashboard(AllReports((missing,), aggregate, example), "all")
    assert dto.scope == "all" and dto.project_id is None
    assert dto.coverage.project_count == 1 and dto.date_unknown_count is None
    assert [(p.project_id, p.reason) for p in dto.unavailable_projects] == [(ID, "not_found")]
    assert dto.example.project_id == "example-webnovel"
    failed_shelf = ProjectReport("all", state="unavailable", reason="too_large", captured_at=AT)
    no_shelf = project_dashboard(AllReports((), failed_shelf), "all")
    assert no_shelf.coverage.project_count is None
    assert no_shelf.message == "记录过多，暂无法完整统计"


def test_partial_current_approval_is_listed_even_when_all_episode_files_are_present():
    report = ProjectReport(
        ID,
        state="partial",
        captured_at=AT,
        current={
            "unknown_episodes": Metric(value=0, unit="集", state="ok", source="本次只读作品快照"),
            "approval_rate": Metric(unit="比例", state="unknown", source="本次只读作品快照"),
        },
    )
    dto = project_dashboard(AllReports((report,), report), "all")
    assert [(issue.project_id, issue.reason) for issue in dto.partial_projects] == [
        (ID, "unreadable")
    ]
    assert dto.unavailable_projects == [] and dto.coverage.available_projects == 1


def test_evaluation_preserves_mean_vs_percent_and_all_excluded():
    ident = EvaluationIdentity(
        dataset_name="样例", node="n1", rubric_version=1, experiment="fixture", repeat=1
    )
    group = EvaluationGroup(
        identity=ident,
        variant="frozen",
        source_sha256s=["a" * 64],
        sample_count=3,
        judge={
            "accuracy": EvaluationMetric(state="ok", numerator=12, denominator=3, excluded_count=0),
            "completeness": EvaluationMetric(
                state="partial",
                numerator=0,
                denominator=0,
                excluded_count=3,
                reason="已排除状态非正常或本维度缺少有效整数评分的样本",
            ),
        },
        program={
            "paragraph_coverage": EvaluationMetric(
                state="ok", numerator=1, denominator=4, excluded_count=0
            )
        },
        exact={},
        within_one={},
    )
    snap = EvaluationSnapshot(
        schemaVersion=1, sources=[SnapshotSource(sha256="a" * 64, size_bytes=1)], groups=[group]
    )
    out = evaluation_dashboard(EvaluationRead("ok", snap))
    g = out.groups[0]
    assert out.schema_version == 1
    assert g.identity.judge_model is None and g.unknown_reasons["judgeModel"]
    assert g.program[0].value == 25 and g.program[0].unit == "percent"
    values = {m.key: m for m in g.judge}
    assert values["accuracy"].value == 4 and values["accuracy"].unit == "score"
    empty = values["completeness"]
    assert (empty.value, empty.denominator, empty.unknown_count, empty.state) == (
        None,
        0,
        3,
        "partial",
    )
    assert "有效样本为 0" in empty.note


def test_oversize_evaluation_fails_locally_with_size_reason(tmp_path: Path):
    from novel2storyboard.server.dashboard_evaluation import SNAPSHOT_BYTES, SNAPSHOT_NAME

    (tmp_path / SNAPSHOT_NAME).write_bytes(b"x" * (SNAPSHOT_BYTES + 1))
    result = evaluation_dashboard(DashboardEvaluationService(tmp_path.resolve()).read())
    assert (result.state, result.reason, result.message) == (
        "unavailable",
        "too_large",
        "记录过多，暂无法完整统计",
    )
    assert result.groups == []


def test_program_core_points_are_counts_in_the_same_unit_as_the_original_metric():
    group = EvaluationGroup(
        identity=EvaluationIdentity(node="n3"),
        sample_count=3,
        source_sha256s=["a" * 64],
        program={
            "core_points_dropped": EvaluationMetric(
                state="ok",
                numerator=2,
                denominator=3,
                excluded_count=0,
            )
        },
        judge={},
        exact={},
        within_one={},
    )
    snapshot = EvaluationSnapshot(
        schemaVersion=1,
        sources=[SnapshotSource(sha256="a" * 64, size_bytes=1)],
        groups=[group],
    )
    metric = evaluation_dashboard(EvaluationRead("ok", snapshot)).groups[0].program[0]
    assert (metric.value, metric.unit, metric.denominator) == (2, "count", 3)
    assert "个数" in metric.label


def _observation(kind, occurred_at, **fields):
    return parse_event(
        {
            "schemaVersion": 1,
            "eventId": str(uuid4()),
            "projectId": ID,
            "occurredAt": occurred_at,
            "producerVersion": "0.1.0",
            "source": "desktop",
            "recordingSessionId": "10000000-0000-4000-a000-000000000002",
            "eventType": kind,
            **fields,
        },
    )


@pytest.mark.parametrize("period", ["all", "last7Days"])
def test_outbound_trend_uses_statistics_window_across_beijing_midnight(period):
    now = datetime(2026, 11, 28, 15, 59, 59, tzinfo=UTC)
    captured_after_midnight = "2026-11-28T16:00:01+00:00"
    fields = {
        "operationId": "10000000-0000-4000-a000-000000000003",
        "targetKind": "shot",
        "targetId": "E01-S01-K01",
        "action": "save",
    }
    quiet = summarize(
        CapturedProject(
            ID,
            events=(
                _observation("author_operation_started", "2026-11-23T08:00:00Z", **fields),
                _observation(
                    "author_operation_finished",
                    "2026-11-27T08:00:00Z",
                    **fields,
                    outcome="committed",
                    hasContentChange=True,
                ),
            ),
            observation_state="ok",
            captured_at=captured_after_midnight,
        ),
        period=period,
        now=now,
    )
    never = summarize(
        CapturedProject("10000000-0000-4000-a000-000000000004"),
        period=period,
        now=now,
    )
    combined = replace(aggregate((quiet, never), now=now), captured_at=captured_after_midnight)
    shelf = project_dashboard(AllReports((quiet, never), combined), period)
    project = project_dashboard(quiet, period)
    expected_days = [f"2026-11-{d}" for d in range(22, 29)]
    assert [point.date for point in shelf.trend] == [point.date for point in project.trend]
    assert [point.date for point in shelf.trend] == expected_days
    single_day = next(point for point in project.trend if point.date == "2026-11-24")
    all_day = next(point for point in shelf.trend if point.date == "2026-11-24")
    assert (single_day.unknown_project_count, all_day.unknown_project_count) == (0, 1)
    assert (single_day.responses.state, all_day.responses.state) == ("ok", "partial")
    assert (single_day.estimated_cost.state, all_day.estimated_cost.state) == ("ok", "partial")
    assert all_day.responses.value == single_day.responses.value == 0
    assert all_day.estimated_cost.value == single_day.estimated_cost.value == 0
    assert all_day.estimated_cost.unit == "yuan"
    assert all_day.estimated_cost.denominator is None


@pytest.mark.parametrize("scope", ["project", "all"])
def test_outbound_undated_responses_keep_complete_totals_and_partial_filtered_values(scope):
    dated_name = "n5__E01.001.json"
    dated = _observation(
        "response_recorded",
        "2026-11-28T08:00:00Z",
        responseId=str(uuid4()),
        logicalCallId=str(uuid4()),
        contentAttemptId=str(uuid4()),
        legacyCall=dated_name,
        usageAvailable=True,
        inputTokens=10,
        outputTokens=2,
        estimatedCost=0.04,
        currency="CNY",
        priceSnapshot={"inputPerMillion": 2000, "outputPerMillion": 10000},
        model="test-model.1",
        executionMode="real",
    )
    capture = CapturedProject(
        ID,
        events=(dated,),
        legacy=(
            parse_legacy(
                dated_name,
                b'{"kind":"call","node":"n5","model":"test-model.1","seconds":1,'
                b'"input_tokens":10,"output_tokens":2,"cost":0.04}',
            ),
            parse_legacy(
                "n5__E01.002.json",
                b'{"kind":"call","node":"n5","model":"test-model.1","seconds":2,'
                b'"input_tokens":90,"output_tokens":58,"cost":2}',
            ),
        ),
        observation_state="ok",
        captured_at=AT,
    )
    now = datetime(2026, 11, 28, 12, tzinfo=UTC)
    expected = {
        "all": {"responses": 2, "estimated_cost": 2.04, "input_tokens": 100, "output_tokens": 60},
        "last7Days": {
            "responses": 1,
            "estimated_cost": 0.04,
            "input_tokens": 10,
            "output_tokens": 2,
        },
    }
    for period, numeric in expected.items():
        report = summarize(capture, period=period, now=now)
        if scope == "all":
            shelf = replace(aggregate((report,), now=now), captured_at=AT)
            result = project_dashboard(AllReports((report,), shelf), period)
        else:
            result = project_dashboard(report, period)
        assert result.model_dump()["dateUnknownCount"] == 1
        assert (result.date_unknown_cost.state, result.date_unknown_cost.value) == ("ok", 2)
        historical = {metric.key: metric for metric in result.historical}
        selected = {metric.key: metric for metric in result.selected_responses}
        for key, value in numeric.items():
            assert historical[key].state == "ok"
            assert historical[key].value == pytest.approx(expected["all"][key])
            assert selected[key].value == pytest.approx(value)
            assert selected[key].state == ("ok" if period == "all" else "partial")
            assert selected[key].unknown_count == (0 if period == "all" else 1)
