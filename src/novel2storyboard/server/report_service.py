"""固定历史报告的只读服务；失败仅影响报告接口，不访问评测执行模块。"""

import hashlib
from pathlib import Path

from novel2storyboard.server.report_metadata import report_metadata
from novel2storyboard.server.report_models import EvaluationReport
from novel2storyboard.server.report_parser import invalid_report, parse_report
from novel2storyboard.server.report_read import read_report


class ReportService:
    def __init__(self, path: Path | None):
        self.path = path

    def read(self) -> EvaluationReport:
        raw = read_report(self.path)
        try:
            text = raw.decode("utf-8")
        except UnicodeError:
            raise invalid_report() from None
        blocks = parse_report(text)
        title, metadata = report_metadata(blocks)
        headings = [block for block in blocks if block.kind == "heading" and block.level == 1]
        # 先从完整正文提取元信息；只去掉已单独展示的唯一主标题，避免误删多标题报告。
        if len(headings) == 1:
            blocks = [block for block in blocks if block is not headings[0]]
        return EvaluationReport(
            title=title,
            source_name="report.md",
            source_sha256=hashlib.sha256(raw).hexdigest(),
            metadata_label=metadata,
            blocks=blocks,
            notices=["这是随应用附带的历史评测报告", "引用文件未随应用收录"],
        )
