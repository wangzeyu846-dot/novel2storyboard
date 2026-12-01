"""格式测试使用手工核对的小文档，XML 检查只用标准库。"""

from io import BytesIO
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from novel2storyboard.server.export_models import ExportDocument

NS = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


def sample_document():
    shot = {
        "label": "镜 01",
        "duration_seconds": 4.5,
        "shot_size": "近景",
        "camera_angle": "平视",
        "camera_move": "固定",
        "beat": "冲突",
        "image": "她抬起头。\n窗边的雨映在脸上。",
        "action": "她看向门口。",
        "characters": ["林晚（紧张；门边）"],
        "dialogue": ["林晚 · 对白：谁在外面？", "旁白：雨还在下。"],
        "source_paragraphs": ["第 1 章 · 第 2 段：她听见敲门。", "第 1 章 · 第 3 段：无人回答。"],
        "trace_notice": "近似追溯",
        "status_label": "已确认",
        "markers": [],
    }
    episode = {
        "label": "第 1 集",
        "title": "夜雨",
        "confirmed": True,
        "shot_count": 1,
        "total_duration_seconds": 4.5,
        "summary_label": "1 镜 · 4.5 秒",
        "status_label": "已确认",
        "warnings": [],
        "scenes": [
            {
                "label": "第 1 场",
                "location_name": "门口",
                "time_of_day_label": "夜晚",
                "shots": [shot],
            }
        ],
    }
    doc = ExportDocument(
        project_name="雨夜",
        exported_at="2026-11-27T00:00:00+00:00",
        is_example=False,
        has_unconfirmed=True,
        aspect_ratio="16:9",
        warnings=["含未确认内容"],
        episodes=[episode],
    )
    pending = doc.episodes[0].model_copy(deep=True)
    pending.label, pending.confirmed, pending.status_label = "第 2 集", False, "未确认"
    pending.scenes[0].shots[0].status_label = "未确认"
    pending.scenes[0].shots[0].markers = ["需人工处理（保底）", "待补全"]
    doc.episodes.append(pending)
    return doc


def xlsx_parts(content):
    with ZipFile(BytesIO(content)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def sheet(content, number=2):
    parts = xlsx_parts(content)
    strings = [
        "".join(item.itertext())
        for item in ET.fromstring(parts["xl/sharedStrings.xml"]).findall("s:si", NS)
    ]
    root = ET.fromstring(parts[f"xl/worksheets/sheet{number}.xml"])
    cells = {}
    for cell in root.findall(".//s:sheetData/s:row/s:c", NS):
        value = cell.find("s:v", NS)
        cells[cell.attrib["r"]] = (
            strings[int(value.text)] if cell.get("t") == "s" else float(value.text)
        )
    return root, cells
