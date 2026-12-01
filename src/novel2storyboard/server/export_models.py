"""M4 导出传输结构；不读取作品、不生成文件、不注册路由。"""

from typing import Annotated, Literal, Self

from pydantic import AfterValidator, Field, StrictBool, field_validator, model_validator

from novel2storyboard.schema.common import NonEmptyStr
from novel2storyboard.schema.enums import AspectRatio
from novel2storyboard.server.dto import DTO, Issue

ExportFormat = Literal["xlsx", "pdf", "json"]
# 沿用审核定位的集号规则；是否属于作品由任务 2 的只读服务判断。
EpisodeId = Annotated[str, Field(pattern=r"^E[0-9]{2,}$", max_length=100)]
Count = Annotated[int, Field(ge=0, le=2**53 - 1, strict=True)]
Seconds = Annotated[float, Field(ge=0, strict=True)]
Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


def _basename_only(value: str) -> str:
    if value in {".", ".."} or any(char in value for char in ("/", "\\", "\0")):
        raise ValueError("建议文件名不能包含路径。")
    return value


FileName = Annotated[NonEmptyStr, AfterValidator(_basename_only)]


class ExportSelection(DTO):
    format: ExportFormat
    episode_ids: list[EpisodeId] | None
    include_unconfirmed: StrictBool

    @field_validator("episode_ids")
    @classmethod
    def unique_episodes(cls, value: list[str] | None) -> list[str] | None:
        if value is not None and len(value) != len(set(value)):
            raise ValueError("导出集列表不能重复。")
        return value


class ExportRequest(ExportSelection):
    revision: NonEmptyStr


class ExportEpisodeOption(DTO):
    episode_id: EpisodeId
    label: NonEmptyStr
    title: str
    shot_count: Count | None
    total_duration_seconds: Seconds | None
    summary_label: NonEmptyStr | None
    selected: StrictBool
    selectable: StrictBool
    unavailable_reason: NonEmptyStr | None
    review_state: Literal["confirmed", "unconfirmed", "unavailable"]
    status_label: NonEmptyStr
    needs_human: StrictBool
    warnings: list[str]

    @model_validator(mode="after")
    def coherent_display(self) -> Self:
        stats = (self.shot_count, self.total_duration_seconds, self.summary_label)
        if any(value is None for value in stats) and not all(value is None for value in stats):
            raise ValueError("镜数、总时长与统计说明必须同时提供或同时为空。")
        if self.selectable:
            if self.unavailable_reason is not None or self.review_state == "unavailable":
                raise ValueError("可选集不能同时标记不可用。")
            if self.shot_count is None:
                raise ValueError("可选集必须有可靠统计。")
        elif self.unavailable_reason is None or self.selected:
            raise ValueError("不可选集必须说明原因且不能被选中。")
        return self


class ExportPreview(DTO):
    revision: NonEmptyStr
    project_name: str
    is_example: StrictBool
    selection: ExportSelection
    episodes: list[ExportEpisodeOption]
    selected_episode_count: Count
    selected_shot_count: Count
    suggested_file_name: FileName
    can_export: StrictBool
    warnings: list[str]
    blocked_issues: list[Issue]

    @field_validator("selection")
    @classmethod
    def resolved_selection(cls, value: ExportSelection) -> ExportSelection:
        if value.episode_ids is None:
            raise ValueError("预览必须返回已经展开的集列表。")
        return value


class ExportShot(DTO):
    label: str
    duration_seconds: Annotated[float, Field(ge=1, strict=True)]
    shot_size: str
    camera_angle: str
    camera_move: str
    beat: str
    image: str
    action: str
    characters: list[str]
    dialogue: list[str]
    source_paragraphs: list[str]
    trace_notice: str | None
    status_label: str
    markers: list[str]


class ExportScene(DTO):
    label: str
    location_name: str | None
    time_of_day_label: str | None
    shots: list[ExportShot]


class ExportEpisode(DTO):
    label: str
    title: str
    confirmed: StrictBool
    shot_count: Count
    total_duration_seconds: Seconds
    summary_label: NonEmptyStr
    status_label: str
    warnings: list[str]
    scenes: list[ExportScene]


class ExportDocument(DTO):
    project_name: str
    exported_at: str
    is_example: StrictBool
    has_unconfirmed: StrictBool
    warnings: list[str]
    # 任务 2 从同次 Captured.parameters 取当前设置，不能读旧设定库或默认成竖屏。
    # 这是作品画幅；不改变 PDF 的 A4 纵向纸张，不代表生成当时的画幅。
    aspect_ratio: AspectRatio
    episodes: list[ExportEpisode]


class PreparedBase(DTO):
    file_name: FileName
    episode_count: Count
    warnings: list[str]


class PreparedBinaryExport(PreparedBase):
    kind: Literal["xlsx", "json"]
    # 此处只冻结形状，任务 4/5 在真实生成与接收时校验 bytes 大小、摘要和 base64。
    content_base64: NonEmptyStr
    byte_length: Annotated[int, Field(gt=0, le=16 * 1024 * 1024, strict=True)]
    sha256: Sha256


class PreparedPdfExport(PreparedBase):
    kind: Literal["pdf"]
    document: ExportDocument


PreparedExport = Annotated[PreparedBinaryExport | PreparedPdfExport, Field(discriminator="kind")]
