"""只用标准库核对实际导出的 ZIP/XLSX，不调用生成器作为答案。"""

import hashlib
import json
import sys
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

NS = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
HEADERS = [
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


def check(kind, target, project, expected):
    selected = expected["ids"]
    originals = {
        name: (project / name).read_bytes()
        for name in ["review1/bible.json", *(f"n5/{eid}.json" for eid in selected)]
    }
    episodes = {eid: json.loads(originals[f"n5/{eid}.json"])["episode"] for eid in selected}
    shots = [
        (eid, shot)
        for eid, ep in episodes.items()
        for scene in ep["scenes"]
        for shot in scene["shots"]
    ]
    with ZipFile(target) as archive:
        names = archive.namelist()
        assert len(names) == len(set(names)), "不能有重复归档成员"
        if kind == "json":
            assert set(names) == {*originals, "导出说明.json", "请先阅读.txt"}
            info = json.loads(archive.read("导出说明.json"))
            for name, content in originals.items():
                assert archive.read(name) == content, f"原字节发生变化：{name}"
                assert info["原文件"][name] == hashlib.sha256(content).hexdigest()
            assert info["包含未确认"] == expected["unconfirmed"]
            assert info["是否示例"] == expected["example"]
            assert len(info["剧集"]) == len(selected)
            if expected["unconfirmed"]:
                assert "含未确认内容，不代表最终审核结果" in archive.read("请先阅读.txt").decode()
            if not expected["example"]:
                assert info["剧集"][0]["审核状态"] == "已确认"
                if "E02" in selected:
                    assert info["剧集"][1]["审核状态"] == "未确认"
                    assert "需人工处理（保底）" in json.dumps(info, ensure_ascii=False)
                    assert "待补全" in json.dumps(info, ensure_ascii=False)
        else:
            strings = [
                "".join(item.itertext())
                for item in ET.fromstring(archive.read("xl/sharedStrings.xml")).findall("s:si", NS)
            ]
            sheet = ET.fromstring(archive.read("xl/worksheets/sheet2.xml"))
            cells = {}
            for cell in sheet.findall(".//s:sheetData/s:row/s:c", NS):
                value = cell.find("s:v", NS)
                cells[cell.get("r")] = (
                    strings[int(value.text)] if cell.get("t") == "s" else float(value.text)
                )
            assert [cells[f"{letter}1"] for letter in "ABCDEFGHIJKLMNO"] == HEADERS
            assert len(sheet.findall(".//s:sheetData/s:row", NS)) == len(shots) + 1
            assert not sheet.findall(".//s:f", NS) and not sheet.findall(".//s:hyperlink", NS)
            for name in names:
                if name.endswith(".rels"):
                    assert b'TargetMode="External"' not in archive.read(name)
            assert sheet.find("s:autoFilter", NS) is not None
            assert sheet.find(".//s:pane", NS).get("state") == "frozen"
            for row, (eid, shot) in enumerate(shots, start=2):
                assert cells[f"A{row}"].startswith(f"第 {int(eid[1:])} 集")
                assert cells[f"D{row}"] == shot["duration_sec"]
                assert cells[f"H{row}"]
                expected_state = "未确认" if expected["example"] or eid == "E02" else "已确认"
                assert cells[f"N{row}"] == expected_state
            if not expected["example"]:
                assert "近似追溯" in cells["M2"]
                if "E02" in selected:
                    markers = " ".join(str(v) for k, v in cells.items() if k.startswith("O"))
                    assert "需人工处理（保底）" in markers and "待补全" in markers
    return {
        "format": kind,
        "episodeCount": len(selected),
        "shotCount": len(shots),
        "bytes": target.stat().st_size,
        "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
    }


if __name__ == "__main__":
    print(
        json.dumps(
            check(sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3]), json.loads(sys.argv[4]))
        )
    )
