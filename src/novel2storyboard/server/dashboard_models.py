"""看板计算的内部值对象；不是 HTTP 或桌面共享合同。"""

from dataclasses import dataclass, field
from typing import Literal

from novel2storyboard.observations.legacy import LegacyRecord
from novel2storyboard.observations.models import Event

State = Literal["ok", "empty", "unrecorded", "unknown", "partial", "unavailable"]


@dataclass(frozen=True)
class Metric:
    value: float | int | None = None
    unit: str = "次"
    numerator: float | int | None = None
    denominator: float | int | None = None
    known_count: int = 0
    unknown_count: int | None = None
    state: State = "unrecorded"
    source: str = "已记录集合"
    note: str = "仅代表已记录集合，不能证明全部历史均已记录。"
    calculation: Literal["sum", "ratio", "mean"] = "sum"


@dataclass(frozen=True)
class CapturedProject:
    project_id: str
    events: tuple[Event, ...] = ()
    legacy: tuple[LegacyRecord, ...] = ()
    current: dict[str, Metric] = field(default_factory=dict)
    observation_state: State = "unrecorded"
    invalid_records: int = 0
    state: State = "ok"
    reason: str | None = None
    captured_at: str | None = None
    is_example: bool = False


@dataclass(frozen=True)
class Coverage:
    project_count: int = 1
    unavailable_projects: int = 0
    invalid_records: int = 0
    gap_events: int = 0
    simulated_responses: int = 0
    unknown_source_responses: int = 0
    undated_responses: int = 0
    dated_responses: int = 0
    earliest_visible_at: str | None = None
    latest_visible_at: str | None = None
    complete_history: bool = False
    note: str = (
        "部分记录：观察可能整批丢失；对象无法识别时作者操作完全没有记录。"
        "日期未知的旧记录不进入日期筛选；各作品分次捕获，不是全局同一瞬间。"
    )


@dataclass(frozen=True)
class ProjectReport:
    project_id: str
    historical: dict[str, Metric] = field(default_factory=dict)
    recorded: dict[str, Metric] = field(default_factory=dict)
    legacy: dict[str, Metric] = field(default_factory=dict)
    current: dict[str, Metric] = field(default_factory=dict)
    groups: dict[str, dict[str, dict[str, Metric]]] = field(default_factory=dict)
    trend: dict[str, dict[str, Metric]] = field(default_factory=dict)
    coverage: Coverage = field(default_factory=Coverage)
    state: State = "ok"
    reason: str | None = None
    captured_at: str | None = None
    is_example: bool = False
    selected_responses: dict[str, Metric] = field(default_factory=dict)
    undated_cost: Metric = field(default_factory=Metric)
    trend_unknown_projects: dict[str, int] = field(default_factory=dict)
    trend_recording_range: tuple[str, str] | None = None
    trend_days: tuple[str, ...] = ()


@dataclass(frozen=True)
class AllReports:
    projects: tuple[ProjectReport, ...]
    aggregate: ProjectReport
    example: ProjectReport | None = None
