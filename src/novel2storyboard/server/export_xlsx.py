"""中文分镜表只从显示文档生成，全部 XML 和最终文件留在内存。"""

import math
import re
import unicodedata
from io import BytesIO

from xlsxwriter import Workbook
from xlsxwriter.utility import cell_autofit_width

from novel2storyboard.server.errors import ServiceError
from novel2storyboard.server.export_limits import check_export_size
from novel2storyboard.server.export_models import ExportDocument

HEADERS = (
    "集",
    "场",
    "镜号",
    "时长（秒）",
    "景别",
    "机位",
    "运镜",
    "情节节拍",
    "画面",
    "动作",
    "出镜角色",
    "台词",
    "对应原文段落",
    "审核状态",
    "镜头标记",
)
WIDTHS = (20, 10, 10, 12, 10, 10, 12, 14, 42, 42, 28, 42, 42, 16, 24)
MAX_WORKSHEET_ROWS = 1_048_576
MAX_ROW_HEIGHT = 409


def _unreadable(where: str, reason: str) -> ServiceError:
    return ServiceError(
        422,
        "export_xlsx_unreadable",
        "export",
        f"{where}：{reason}，无法完整显示为 Excel 分镜表，请改用 PDF 或 JSON。",
    )


def _pixel_width(char: str) -> float:
    if char == "\t":
        return 32
    if unicodedata.combining(char):
        return 0
    # 库的西文字宽表以 Calibri 为基准，预留苹方及替代字体余量；非 ASCII 按全角估计。
    return max(0 if char.isascii() else 16, math.ceil((cell_autofit_width(char) - 8) * 1.2))


def _wrapped_lines(line: str, capacity: float) -> int:
    count, used = 1, 0.0
    # 西文按词换行，不能只将整段字宽除以列宽，否则每行未用满的空间会被漏算。
    for token in re.findall(r"[!-~]+|[^!-~]", line):
        pixels = sum(_pixel_width(char) for char in token)
        if used and used + pixels > capacity:
            count += 1
            used = 0
        if pixels > capacity:
            extra = math.ceil(pixels / capacity) - 1
            count += extra
            pixels -= extra * capacity
        used += pixels
    return count


def _row_height(values: list[str | float], widths: tuple[int, ...], where: str) -> float:
    lines = 1
    for value, width in zip(values, widths, strict=True):
        if not isinstance(value, str):
            continue
        if len(value.encode("utf-16-le")) // 2 > 32767:
            raise _unreadable(where, "单元格超过 32767 字符限制")
        # 列宽单位近似为 7 像素，扣除边距；行高按点设置，超限时不能截断。
        count = 0
        for line in value.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
            count += _wrapped_lines(line, (width - 2) * 7)
        lines = max(lines, count)
    height = max(30, lines * 16 + 10)
    if height > MAX_ROW_HEIGHT:
        raise _unreadable(where, "内容换行后超过可读行高")
    return height


def _rows(document: ExportDocument) -> list[tuple[list[str | float], bool, str]]:
    rows = []
    for episode in document.episodes:
        label = " · ".join(filter(None, (episode.label, episode.title)))
        for scene in episode.scenes:
            for shot in scene.shots:
                source = [shot.trace_notice] if shot.trace_notice else []
                source.extend(shot.source_paragraphs)
                values = [
                    label,
                    scene.label,
                    shot.label,
                    shot.duration_seconds,
                    shot.shot_size,
                    shot.camera_angle,
                    shot.camera_move,
                    shot.beat,
                    shot.image,
                    shot.action,
                    "\n".join(shot.characters),
                    "\n".join(shot.dialogue),
                    "\n".join(source),
                    shot.status_label,
                    "\n".join(shot.markers),
                ]
                where = f"{episode.label} · {scene.label} · {shot.label}"
                rows.append((values, not episode.confirmed, where))
    return rows


def _notes(document: ExportDocument) -> list[list[str]]:
    rows = [
        [
            "导出说明",
            "含未确认内容，不代表最终审核结果" if document.has_unconfirmed else "所选集均已确认",
        ],
        ["作品名", document.project_name],
        ["导出时间", document.exported_at],
        ["来源", "内置示例" if document.is_example else "作者作品"],
    ]
    rows.extend(["提示", warning] for warning in document.warnings)
    for episode in document.episodes:
        rows.append(
            [episode.label, f"{episode.title}\n{episode.summary_label}\n{episode.status_label}"]
        )
        rows.extend([f"{episode.label}提示", warning] for warning in episode.warnings)
    return rows


def _write(sheet, row: int, values, formats, height: float) -> None:
    results = [sheet.set_row(row, height)]
    for column, (value, style) in enumerate(zip(values, formats, strict=True)):
        # 禁止通用 write() 猜测作者文字的类型，时长是唯一数值列。
        method = sheet.write_string if isinstance(value, str) else sheet.write_number
        results.append(method(row, column, value, style))
    if any(code != 0 for code in results):
        raise ServiceError(
            422, "export_xlsx_failed", "export", "Excel 内容未能完整写入，请改用 PDF 或 JSON。"
        )


def build_xlsx(document: ExportDocument) -> bytes:
    check_export_size(len(document.model_dump_json().encode("utf-8")))
    rows, notes = _rows(document), _notes(document)
    if len(rows) + 1 > MAX_WORKSHEET_ROWS or len(notes) > MAX_WORKSHEET_ROWS:
        raise _unreadable("所选集", "超过工作表行数限制")
    heights = [_row_height(values, WIDTHS, where) for values, _, where in rows]
    note_heights = [_row_height(values, (22, 96), f"导出说明 · {values[0]}") for values in notes]
    output = BytesIO()
    with Workbook(
        output,
        {
            "in_memory": True,
            "strings_to_formulas": False,
            "strings_to_urls": False,
            "strings_to_numbers": False,
        },
    ) as book:
        base = {"font_name": "PingFang SC", "font_size": 11, "valign": "top", "text_wrap": True}
        normal = book.add_format(base)
        pending = book.add_format({**base, "bg_color": "#FFF4E5"})
        number = book.add_format({**base, "num_format": "0.##"})
        pending_number = book.add_format({**base, "bg_color": "#FFF4E5", "num_format": "0.##"})
        flagged = book.add_format({**base, "font_color": "#A23B32", "bg_color": "#FFF0EE"})
        header = book.add_format(
            {**base, "bold": True, "bg_color": "#2F5FD0", "font_color": "#FFFFFF"}
        )
        note_sheet = book.add_worksheet("导出说明")
        note_sheet.set_column(0, 0, 22)
        note_sheet.set_column(1, 1, 96)
        for row, (values, height) in enumerate(zip(notes, note_heights, strict=True)):
            _write(note_sheet, row, values, [header, normal], height)
        sheet = book.add_worksheet("分镜表")
        sheet.activate()
        sheet.freeze_panes(1, 3)
        sheet.autofilter(0, 0, len(rows), 14)
        for column, width in enumerate(WIDTHS):
            sheet.set_column(column, column, width)
        _write(sheet, 0, list(HEADERS), [header] * 15, 32)
        for row, ((values, unconfirmed, _), height) in enumerate(
            zip(rows, heights, strict=True), 1
        ):
            styles = [pending if unconfirmed else normal] * 15
            styles[3] = pending_number if unconfirmed else number
            if "需人工处理（保底）" in values[14] or "待补全" in values[14]:
                styles[14] = flagged
            _write(sheet, row, values, styles, height)
    content = output.getvalue()
    check_export_size(len(content))
    return content
