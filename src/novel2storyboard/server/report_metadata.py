"""只从报告开头明确的标题与元信息生成摘要，不补猜日期或审定状态。"""

import re
from datetime import date

from novel2storyboard.server.report_models import ReportBlock, ReportInline


def _plain(content: list[ReportInline]) -> str:
    return "".join(
        node.text
        if node.kind in {"text", "code"}
        else "\n"
        if node.kind == "break"
        else _plain(node.children)
        for node in content
    )


def _reliable(content: list[ReportInline]) -> bool:
    # 划掉或作为代码示例的标题/状态不代表当前元信息，不能抹掉格式后宣称已审定。
    return all(
        node.kind == "text" or (node.kind in {"strong", "emphasis"} and _reliable(node.children))
        for node in content
    )


def report_metadata(blocks: list[ReportBlock]) -> tuple[str, str | None]:
    headings = [block for block in blocks if block.kind == "heading" and block.level == 1]
    title = _plain(headings[0].content) if headings else "评测报告"
    if len(headings) != 1 or blocks[0] is not headings[0] or not _reliable(headings[0].content):
        return title, None
    versions = re.findall(r"第[一二三四五六七八九十百零〇两0-9]+版", title)
    if len(versions) != 1:
        return title, None
    fields: dict[str, list[str]] = {"日期": [], "状态": []}
    for block in blocks[1:]:
        if block.kind != "list":
            break
        for item in block.items:
            if len(item) != 1 or item[0].kind != "paragraph":
                continue
            line = _plain(item[0].content)
            match = re.fullmatch(r"(日期|状态)\s*[：:]\s*(.+)", line)
            if match:
                if not _reliable(item[0].content):
                    return title, None
                fields[match[1]].append(match[2])
    if any(len(values) != 1 for values in fields.values()):
        return title, None
    day = fields["日期"][0]
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", day):
        return title, None
    try:
        date.fromisoformat(day)
    except ValueError:
        return title, None
    state = re.match(r"^(已审定|待审定|未审定|草稿)(?=$|[（(，,。；;])", fields["状态"][0])
    return title, f"{versions[0]} · {day} · {state[1]}" if state else None
