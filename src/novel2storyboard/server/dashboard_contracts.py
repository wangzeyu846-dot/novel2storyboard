"""镜书只读看板的对外合同。下划线指标标识稳定，对象字段按 DTO 统一转为 camelCase。"""

from typing import Literal, Self

from pydantic import ConfigDict, Field, model_validator
from pydantic.alias_generators import to_camel

from novel2storyboard.server.dashboard_evaluation import (
    CalibrationKind,
    EvaluationIdentity,
    EvaluationVariant,
    JudgeNode,
)
from novel2storyboard.server.dashboard_models import State as DashboardMetricState
from novel2storyboard.server.dto import DTO

DashboardScope = Literal["project", "all"]
DashboardRange = Literal["all", "last7Days"]
DashboardErrorCode = Literal[
    "invalid_parameter", "unauthorized", "dashboard_unavailable", "http_error", "storage_error"
]
DashboardReason = Literal[
    "busy",
    "not_found",
    "unreadable",
    "unsafe",
    "changed",
    "too_large",
    "recovery_required",
    "invalid_index",
    "evaluation_unavailable",
]
DashboardSource = Literal[
    "recorded", "legacyCall", "legacySummary", "history", "current", "example", "evaluation"
]
DashboardUnit = Literal["count", "token", "yuan", "ms", "percent", "score", "shot", "episode"]
DashboardDimension = Literal["node", "model", "origin"]
DashboardMetricKey = Literal[
    "responses",
    "input_tokens",
    "output_tokens",
    "estimated_cost",
    "response_ms",
    "generation_ms",
    "content_retries",
    "content_retry_rate",
    "first_pass_rate",
    "network_retries",
    "network_retry_rate",
    "logical_ms",
    "fallback_shots",
    "fallback_shot_rate",
    "fallback_generation_rate",
    "planned_episodes",
    "generated_episodes",
    "ungenerated_episodes",
    "unknown_episodes",
    "approved_episodes",
    "approval_rate",
    "needs_human",
    "needs_human_rate",
    "omitted_episodes",
    "author_saves",
    "author_handles",
    "author_deletes",
    "author_approvals",
    "author_reopens",
    "author_rejected",
    "author_unknown",
    "paragraph_coverage",
    "quote_found_ratio",
    "inferred_ratio",
    "episode_chars_in_target",
    "core_points_dropped",
    "verbatim_line_ratio",
    "dialogue_chars_in_target",
    "duration_in_target",
    "shots_in_target",
    "padded_shot_ratio",
    "generation_retry_rate",
    "generation_first_pass_rate",
    "accuracy",
    "completeness",
    "basis_honesty",
    "selection",
    "hook_concrete",
    "hook_boundary",
    "synopsis_facts",
    "faithful",
    "playable",
    "narration",
    "one_beat",
    "drawable",
]
DashboardUnknownField = Literal[
    "datasetName",
    "datasetVersion",
    "datasetFingerprint",
    "node",
    "rubricVersion",
    "rubricFingerprint",
    "experiment",
    "configVersion",
    "repeat",
    "judgeModel",
    "dataDate",
    "annotationSource",
    "sampleCount",
]


class DashboardMetric(DTO):
    key: DashboardMetricKey
    label: str
    state: DashboardMetricState
    value: float | int | None
    numerator: float | int | None
    denominator: float | int | None
    unit: DashboardUnit
    source: DashboardSource
    known_count: int | None
    unknown_count: int | None
    note: str

    @model_validator(mode="after")
    def check_denominator(self) -> Self:
        if self.denominator == 0 and self.value is not None:
            raise ValueError("分母为零时无可显示的值")
        return self


class DashboardCoverage(DTO):
    project_count: int | None
    available_projects: int | None
    unavailable_projects: int | None
    invalid_records: int | None
    gap_events: int | None
    simulated_responses: int | None
    unknown_source_responses: int | None
    dated_responses: int | None
    earliest_visible_at: str | None
    latest_visible_at: str | None
    complete_history: bool
    note: str


class DashboardGroup(DTO):
    dimension: DashboardDimension
    name: str
    metrics: list[DashboardMetric]


class DashboardDay(DTO):
    date: str
    unknown_project_count: int
    responses: DashboardMetric
    estimated_cost: DashboardMetric


class DashboardProjectIssue(DTO):
    project_id: str
    reason: DashboardReason
    message: str


class DashboardExample(DTO):
    project_id: str
    state: DashboardMetricState
    reason: DashboardReason | None
    message: str | None
    current: list[DashboardMetric]


class DashboardResponse(DTO):
    scope: DashboardScope
    range: DashboardRange
    project_id: str | None
    is_example: bool
    captured_at: str
    recording_since: str | None
    state: DashboardMetricState
    reason: DashboardReason | None
    message: str | None
    coverage: DashboardCoverage
    date_unknown_count: int | None
    date_unknown_cost: DashboardMetric
    selected_responses: list[DashboardMetric]
    historical: list[DashboardMetric]
    recorded: list[DashboardMetric]
    legacy: list[DashboardMetric]
    current: list[DashboardMetric]
    groups: list[DashboardGroup]
    trend: list[DashboardDay]
    unavailable_projects: list[DashboardProjectIssue]
    partial_projects: list[DashboardProjectIssue]
    example: DashboardExample | None


class DashboardEvaluationIdentity(EvaluationIdentity):
    model_config = ConfigDict(
        alias_generator=to_camel,
        validate_by_name=True,
        serialize_by_alias=True,
        json_schema_serialization_defaults_required=True,
    )


class DashboardEvaluationGroup(DTO):
    identity: DashboardEvaluationIdentity
    variant: EvaluationVariant | None
    judge_node: JudgeNode | None
    calibration_kind: CalibrationKind | None
    sample_count: int | None
    rubric_version_label: str
    unknown_reasons: dict[DashboardUnknownField, str]
    limitations: list[str]
    source_sha256s: list[str] = Field(alias="sourceSha256s")
    program: list[DashboardMetric]
    judge: list[DashboardMetric]
    exact: list[DashboardMetric]
    within_one: list[DashboardMetric]


class DashboardEvaluationSource(DTO):
    sha256: str
    size_bytes: int


class EvaluationDashboard(DTO):
    state: Literal["ok", "unavailable"]
    reason: DashboardReason | None
    message: str | None
    schema_version: Literal[1] | None
    sources: list[DashboardEvaluationSource]
    groups: list[DashboardEvaluationGroup]
