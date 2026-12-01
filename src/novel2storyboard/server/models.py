"""M1 的作品、报价与任务合同；此处不执行模型调用或注册路由。"""

from typing import Annotated, Literal

from pydantic import Field, field_validator
from pydantic_core import PydanticCustomError

from novel2storyboard.schema.enums import AspectRatio
from novel2storyboard.server.dto import DTO, Issue

PositiveNumber = Annotated[float, Field(gt=0, strict=True)]
PositiveInteger = Annotated[int, Field(gt=0, strict=True)]


class ApiSuccess[T](DTO):
    ok: Literal[True] = True
    data: T


class ApiFailure(DTO):
    ok: Literal[False] = False
    issues: list[Issue]


type ApiResult[T] = Annotated[ApiSuccess[T] | ApiFailure, Field(discriminator="ok")]


class AdaptationParameters(DTO):
    duration_sec: tuple[PositiveNumber, PositiveNumber] = (60, 90)
    shots: tuple[PositiveInteger, PositiveInteger] = (15, 25)
    aspect_ratio: AspectRatio = AspectRatio.PORTRAIT
    style_note: str = ""
    max_cost_per_run: PositiveNumber = 10

    @field_validator("duration_sec", "shots")
    @classmethod
    def ordered_range(cls, value: tuple) -> tuple:
        if value[0] > value[1]:
            raise PydanticCustomError("range_order", "最小值不能大于最大值。")
        return value


class ChapterPreview(DTO):
    chapter: int
    title: str
    paragraph_count: int
    char_count: int


class ImportPreview(DTO):
    preview_id: str
    display_name: str | None
    chapter_count: int
    paragraph_count: int
    char_count: int
    chapters: list[ChapterPreview]


class CreateProjectInput(DTO):
    name: str
    preview_id: str
    parameters: AdaptationParameters


ProjectStage = Literal["new", "running", "review1", "review2", "done", "failed"]


class ProjectSummary(DTO):
    project_id: str
    name: str
    is_example: bool
    read_only: bool
    chapter_count: int
    episode_count: int | None
    stage: ProjectStage
    stage_label: str
    spent_yuan: float | None
    cost_source: Literal["recorded", "unavailable"]
    updated_at: str


class RemovalResult(DTO):
    """只移除书架索引；不会删除原文或产物。"""

    removed: bool
    message: Literal["文件仍保留在应用数据目录。"] = "文件仍保留在应用数据目录。"


UnitStatus = Literal["pending", "running", "done", "awaiting_review", "approved", "failed"]


class UnitSnapshot(DTO):
    key: str
    label: str
    status: UnitStatus
    status_label: str
    stale_reason: str | None
    degraded: bool
    warnings: list[str]
    failure: str | None


class PipelineStep(DTO):
    id: Literal["n1", "n2", "n3", "review1", "n4", "n5", "review2"]
    label: str
    status: UnitStatus | Literal["mixed"]
    unit_keys: list[str]
    warning_count: int
    degraded_count: int
    stale_count: int


class ProjectOverview(DTO):
    project: ProjectSummary
    parameters: AdaptationParameters
    steps: list[PipelineStep]
    units: list[UnitSnapshot]
    active_job_id: str | None
    can_run: bool
    can_edit_parameters: bool
    blocked_issues: list[Issue]


class RunRequest(DTO):
    action: Literal["run"]


class RerunRequest(DTO):
    action: Literal["rerun"]
    key: str


QuoteRequest = Annotated[RunRequest | RerunRequest, Field(discriminator="action")]


class QuoteLine(DTO):
    node: Literal["n1", "n2", "n3", "n4", "n5"]
    label: str
    model: str
    calls: int
    max_calls: int
    expected_cost_yuan: float
    max_cost_yuan: float


class CostQuote(DTO):
    quote_id: str
    project_id: str
    request: QuoteRequest
    scope: Literal["review1", "review2", "unit", "none"]
    calls: int
    max_calls: int
    expected_cost_yuan: float
    max_cost_yuan: float
    run_limit_yuan: float
    lines: list[QuoteLine]
    detail: str
    human_changes: list[str]
    can_start: bool
    blocked_issues: list[Issue]


class StartJobInput(DTO):
    project_id: str
    quote_id: str
    request_id: str
    force: bool


JobState = Literal[
    "starting", "running", "stop_requested", "cancelled", "finished", "failed", "interrupted"
]


class JobSnapshot(DTO):
    job_id: str
    project_id: str
    action: Literal["run", "rerun"]
    state: JobState
    current_key: str | None
    last_seq: int
    ran: list[str]
    skipped: list[str]
    spent_yuan: float
    stopped_at: str | None
    message: str
    issues: list[Issue]


class JobEvent(DTO):
    job_id: str
    seq: int
    type: Literal["start", "done", "stop_requested", "finished", "failed", "cancelled"]
    snapshot: JobSnapshot


class JobEventMessage(DTO):
    kind: Literal["event"] = "event"
    event: JobEvent


class JobSnapshotMessage(DTO):
    kind: Literal["snapshot"] = "snapshot"
    snapshot: JobSnapshot


class JobErrorMessage(DTO):
    kind: Literal["error"] = "error"
    issues: list[Issue]


JobStreamMessage = Annotated[
    JobEventMessage | JobSnapshotMessage | JobErrorMessage, Field(discriminator="kind")
]


class KeepResult(DTO):
    warnings: list[str]
