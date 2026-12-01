"""验证可交付内容、只读内存生成及不能静默截断的边界。"""

import tempfile
from xml.etree import ElementTree as ET

import pytest
from export_format_helpers import NS, sample_document, sheet, xlsx_parts
from export_helpers import document, tree

from novel2storyboard.server.errors import ServiceError


def build(doc):
    from novel2storyboard.server.export_xlsx import build_xlsx

    return build_xlsx(doc)


def test_fifteen_columns_order_rows_numeric_duration_and_full_text():
    content = build(sample_document())
    root, cells = sheet(content)
    assert [cells[f"{c}1"] for c in "ABCDEFGHIJKLMNO"] == [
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
    ]
    assert len(root.findall("s:sheetData/s:row", NS)) == 3
    assert cells["A2"] == "第 1 集 · 夜雨"
    assert cells["B2"] == "第 1 场" and cells["C2"] == "镜 01"
    assert cells["D2"] == 4.5 and cells["H2"] == "冲突"
    assert cells["I2"] == "她抬起头。\n窗边的雨映在脸上。"
    assert cells["L2"] == "林晚 · 对白：谁在外面？\n旁白：雨还在下。"
    assert cells["M2"] == "近似追溯\n第 1 章 · 第 2 段：她听见敲门。\n第 1 章 · 第 3 段：无人回答。"
    assert cells["N2"] == "已确认" and cells["N3"] == "未确认"
    assert "需人工处理（保底）" in cells["O3"] and "待补全" in cells["O3"]
    _, notes = sheet(content, 1)
    text = "\n".join(str(v) for v in notes.values())
    for value in ("雨夜", "2026-11-27", "第 1 集", "第 2 集", "已确认", "未确认"):
        assert value in text


def test_layout_has_blue_white_header_wrapping_freeze_filter_and_readable_height():
    content = build(sample_document())
    root, _ = sheet(content)
    pane = root.find("s:sheetViews/s:sheetView/s:pane", NS)
    assert pane.attrib.items() >= {"xSplit": "3", "ySplit": "1", "topLeftCell": "D2"}.items()
    assert root.find("s:autoFilter", NS).get("ref") == "A1:O3"
    assert len(root.findall("s:cols/s:col", NS)) >= 10
    styles = ET.fromstring(xlsx_parts(content)["xl/styles.xml"])
    xfs = styles.find("s:cellXfs", NS)
    header = xfs[int(root.find("s:sheetData/s:row/s:c", NS).get("s"))]
    fill = styles.find("s:fills", NS)[int(header.get("fillId"))]
    font = styles.find("s:fonts", NS)[int(header.get("fontId"))]
    assert fill.find("s:patternFill/s:fgColor", NS).get("rgb") == "FF2F5FD0"
    assert font.find("s:color", NS).get("rgb") == "FFFFFFFF"
    rows = root.findall("s:sheetData/s:row", NS)
    for row in rows[1:]:
        assert 45 <= float(row.get("ht")) <= 409
        for cell in row.findall("s:c", NS):
            alignment = xfs[int(cell.get("s"))].find("s:alignment", NS)
            assert alignment.get("wrapText") == "1" and alignment.get("vertical") == "top"
    assert rows[1].findall("s:c", NS)[13].get("s") != rows[2].findall("s:c", NS)[13].get("s")


@pytest.mark.parametrize(
    "value",
    [
        '=HYPERLINK("https://invalid.test","点我")',
        "+1+2",
        "-1+2",
        "@SUM(A1)",
        "https://invalid.test",
        "中文，。‘引号’ & < >",
    ],
)
def test_all_author_text_stays_literal_without_formulas_or_external_links(value):
    doc = sample_document()
    doc.project_name = value
    shot = doc.episodes[0].scenes[0].shots[0]
    shot.image = shot.action = value
    shot.dialogue = [value, "第二行"]
    content = build(doc)
    _, cells = sheet(content)
    assert cells["I2"] == value and cells["J2"] == value
    assert cells["L2"] == value + "\n第二行"
    assert value in sheet(content, 1)[1].values()
    for name, body in xlsx_parts(content).items():
        if name.endswith(".xml"):
            root = ET.fromstring(body)
            assert not root.findall(".//s:f", NS) and not root.findall(".//s:hyperlink", NS)
        if name.endswith(".rels"):
            assert b'TargetMode="External"' not in body


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("字" * 32768, "32767"),
        ("字" * 32767, "行高"),
        ("末行\n" * 40, "行高"),
        ("中" * 1000, "行高"),
    ],
)
def test_unreadable_or_overlong_cells_refuse_instead_of_truncating(value, message):
    doc = sample_document()
    doc.episodes[0].scenes[0].shots[0].action = value
    with pytest.raises(ServiceError) as error:
        build(doc)
    issue = error.value.issues[0]
    assert message in issue.message and "第 1 集" in issue.message and "镜 01" in issue.message
    assert "PDF" in issue.message and "JSON" in issue.message


def test_long_but_readable_lines_are_preserved():
    doc = sample_document()
    text = "一个可以换行阅读的长句，" * 12
    doc.episodes[0].scenes[0].shots[0].action = text
    assert sheet(build(doc))[1]["J2"] == text


def test_wide_ascii_text_cannot_overflow_fixed_row_height():
    doc = sample_document()
    doc.episodes[0].scenes[0].shots[0].image = "W" * 900
    with pytest.raises(ServiceError) as error:
        build(doc)
    assert all(
        part in error.value.issues[0].message for part in ("第 1 集", "第 1 场", "镜 01", "行高")
    )


def test_readable_wide_ascii_gets_enough_height():
    doc = sample_document()
    doc.episodes[0].scenes[0].shots[0].image = "W" * 300
    root, cells = sheet(build(doc))
    assert cells["I2"] == "W" * 300
    assert float(root.findall("s:sheetData/s:row", NS)[1].get("ht")) >= 250


def test_word_wrapping_cannot_hide_lines_at_the_excel_height_limit():
    doc = sample_document()
    doc.episodes[0].scenes[0].shots[0].image = ("W" * 18 + " ") * 25
    with pytest.raises(ServiceError) as error:
        build(doc)
    assert "行高" in error.value.issues[0].message


@pytest.mark.parametrize("limit", [10, 4000])
def test_input_and_final_file_limits_do_not_return_partial_xlsx(monkeypatch, limit):
    from novel2storyboard.server import export_limits

    monkeypatch.setattr(export_limits, "MAX_EXPORT_BYTES", limit)
    with pytest.raises(ServiceError) as error:
        build(sample_document())
    assert error.value.issues[0].code == "export_too_large"


def test_xlsx_row_limit_is_rejected_before_writing(monkeypatch):
    from novel2storyboard.server import export_xlsx

    monkeypatch.setattr(export_xlsx, "MAX_WORKSHEET_ROWS", 2)
    with pytest.raises(ServiceError) as error:
        build(sample_document())
    assert "行数" in error.value.issues[0].message


def test_library_write_error_is_not_reported_as_success(monkeypatch):
    from xlsxwriter.worksheet import Worksheet

    monkeypatch.setattr(Worksheet, "write_string", lambda *a, **k: -2)
    with pytest.raises(ServiceError):
        build(sample_document())


def test_real_captured_document_builds_without_disk_writes(review2_storage_case, monkeypatch):
    doc = document(review2_storage_case, ids=["E01"])
    before = tree(review2_storage_case[0].root)

    def no_temp(*args, **kwargs):
        pytest.fail("内存导出不能创建临时文件")

    monkeypatch.setattr(tempfile, "mkstemp", no_temp)
    result = build(doc)
    assert result.startswith(b"PK")
    assert tree(review2_storage_case[0].root) == before
