"""报告只传受限文本树；Markdown 读取与元信息提取留任务 4。"""

from typing import Annotated, Any, Literal

from pydantic import ConfigDict, Field, StrictBool, field_validator

from novel2storyboard.schema.common import NonEmptyStr
from novel2storyboard.server.dto import DTO


class ReportDTO(DTO):
    # 只接受 JSON 数组形状；不能先跳过限额遍历，再把元组或迭代器转换成列表。
    model_config = ConfigDict(strict=True)


class ReportText(ReportDTO):
    kind: Literal["text", "code"]
    text: str


class ReportSpan(ReportDTO):
    kind: Literal["strong", "emphasis", "strike"]
    children: list["ReportInline"]


class ReportBreak(ReportDTO):
    kind: Literal["break"]


ReportInline = Annotated[ReportText | ReportSpan | ReportBreak, Field(discriminator="kind")]


class ReportHeading(ReportDTO):
    kind: Literal["heading"]
    level: Annotated[int, Field(ge=1, le=6, strict=True)]
    content: list[ReportInline]


class ReportParagraph(ReportDTO):
    kind: Literal["paragraph"]
    content: list[ReportInline]


class ReportList(ReportDTO):
    kind: Literal["list"]
    ordered: StrictBool
    start: Annotated[int, Field(ge=1, le=2**53 - 1, strict=True)]
    items: list[list["ReportBlock"]]


class ReportQuote(ReportDTO):
    kind: Literal["quote"]
    children: list["ReportBlock"]


class ReportTable(ReportDTO):
    kind: Literal["table"]
    header: list[list[ReportInline]]
    rows: list[list[list[ReportInline]]]


class ReportCode(ReportDTO):
    kind: Literal["code"]
    text: str


class ReportRule(ReportDTO):
    kind: Literal["rule"]


ReportBlock = Annotated[
    ReportHeading
    | ReportParagraph
    | ReportList
    | ReportQuote
    | ReportTable
    | ReportCode
    | ReportRule,
    Field(discriminator="kind"),
]


class EvaluationReport(ReportDTO):
    title: str
    source_name: Literal["report.md"]
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    # 任务 4 仅从同份固定报告明确的标题/日期/状态组成摘要；任一缺失或不可靠则为 null。
    # 不用应用版本、修改时间或当前日期代替；原始状态行与限制仍完整保留在 blocks。
    metadata_label: NonEmptyStr | None
    blocks: list[ReportBlock]
    notices: list[str]

    @field_validator("blocks", mode="before")
    @classmethod
    def bounded_tree(cls, value: Any) -> Any:
        # 在递归解析前限制有 kind 的内容节点；数组不增加深度，单元格与行内节点也计数。
        stack = [(value, 0)]
        count = 0
        while stack:
            item, depth = stack.pop()
            if isinstance(item, DTO):
                item = vars(item)
            if isinstance(item, list):
                stack.extend((child, depth) for child in item)
            elif isinstance(item, dict):
                if "kind" in item:
                    count += 1
                    depth += 1
                    if depth > 32 or count > 50_000:
                        raise ValueError("报告内容树超出允许的深度或节点数。")
                stack.extend((child, depth) for child in item.values())
        return value


ReportSpan.model_rebuild()
ReportList.model_rebuild()
ReportQuote.model_rebuild()
EvaluationReport.model_rebuild()
