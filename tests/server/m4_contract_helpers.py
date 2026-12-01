"""独立手写的合同样例；不借助生产代码生成预期值。"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]


def selection():
    return {"format": "xlsx", "episodeIds": ["E01"], "includeUnconfirmed": False}


def episode_option():
    return {
        "episodeId": "E01",
        "label": "第 1 集",
        "title": "雨夜",
        "shotCount": 19,
        "totalDurationSeconds": 78,
        "summaryLabel": "19 镜 · 78 秒",
        "selected": True,
        "selectable": True,
        "unavailableReason": None,
        "reviewState": "confirmed",
        "statusLabel": "已确认",
        "needsHuman": False,
        "warnings": [],
    }


def preview():
    return {
        "revision": "revision-1",
        "projectName": "雨夜",
        "isExample": False,
        "selection": selection(),
        "episodes": [episode_option()],
        "selectedEpisodeCount": 1,
        "selectedShotCount": 19,
        "suggestedFileName": "雨夜.xlsx",
        "canExport": True,
        "warnings": [],
        "blockedIssues": [],
    }


def document():
    return {
        "projectName": "雨夜",
        "exportedAt": "2026-11-26T10:00:00+08:00",
        "isExample": False,
        "hasUnconfirmed": True,
        "warnings": [],
        "aspectRatio": "16:9",
        "episodes": [
            {
                "label": "第 1 集",
                "title": "雨夜",
                "confirmed": False,
                "shotCount": 1,
                "totalDurationSeconds": 3.5,
                "summaryLabel": "1 镜 · 3.5 秒",
                "statusLabel": "未确认",
                "warnings": ["需人工处理"],
                "scenes": [
                    {
                        "label": "第 1 场",
                        "locationName": "门口",
                        "timeOfDayLabel": None,
                        "shots": [
                            {
                                "label": "镜 01",
                                "durationSeconds": 3.5,
                                "shotSize": "中景",
                                "cameraAngle": "平视",
                                "cameraMove": "固定",
                                "beat": "铺垫",
                                "image": "  雨滴落下\n保留原文换行  ",
                                "action": "推门",
                                "characters": ["林晚"],
                                "dialogue": ["林晚：有人吗？"],
                                "sourceParagraphs": ["第 1 章 · 第 2 段：雨夜。"],
                                "traceNotice": "近似追溯",
                                "statusLabel": "未确认",
                                "markers": ["需人工处理（保底）"],
                            }
                        ],
                    }
                ],
            }
        ],
    }


def prepared(kind="pdf"):
    common = {
        "kind": kind,
        "fileName": f"雨夜.{kind if kind != 'json' else 'zip'}",
        "episodeCount": 1,
        "warnings": [],
    }
    return {
        **common,
        **(
            {"document": document()}
            if kind == "pdf"
            else {
                "contentBase64": "UEs=",
                "byteLength": 2,
                "sha256": "a" * 64,
            }
        ),
    }


def report():
    return {
        "title": "评测报告",
        "sourceName": "report.md",
        "sourceSha256": "b" * 64,
        "metadataLabel": "第一版 · 2026-11-20 · 已审定",
        "notices": ["引用文件未随应用收录"],
        "blocks": [
            {"kind": "heading", "level": 1, "content": [{"kind": "text", "text": "评测报告"}]},
            {
                "kind": "paragraph",
                "content": [
                    {
                        "kind": "strong",
                        "children": [
                            {
                                "kind": "emphasis",
                                "children": [
                                    {
                                        "kind": "strike",
                                        "children": [{"kind": "text", "text": "旧结论"}],
                                    }
                                ],
                            }
                        ],
                    },
                    {"kind": "code", "text": "n2s"},
                    {"kind": "break"},
                    {"kind": "text", "text": '<script>alert("原文")</script>'},
                ],
            },
            {
                "kind": "list",
                "ordered": True,
                "start": 2,
                "items": [
                    [{"kind": "paragraph", "content": [{"kind": "text", "text": "样本量小"}]}]
                ],
            },
            {"kind": "quote", "children": [{"kind": "paragraph", "content": []}]},
            {
                "kind": "table",
                "header": [[{"kind": "text", "text": "指标"}]],
                "rows": [[[{"kind": "text", "text": "2.0 → 3.0"}]]],
            },
            {"kind": "code", "text": "  <b>原样文本</b>\n"},
            {"kind": "rule"},
        ],
    }


def compile_wire(tmp_path, examples, imports, extra=""):
    tsc = ROOT / "desktop/node_modules/.bin/tsc"
    if sys.platform != "darwin" or not tsc.exists():
        pytest.skip("跨语言合同检查只在 Mac 使用已有 node_modules。")
    lines = [
        f"import type {{ {imports} }} from {json.dumps(str(ROOT / 'desktop/shared/contracts.js'))};"
    ]
    lines.extend(
        f"const sample{i} = {value} satisfies {name};" for i, (name, value) in enumerate(examples)
    )
    path = tmp_path / "m4-contract.mts"
    path.write_text("\n".join(lines) + "\n" + extra)
    result = subprocess.run(
        [
            str(tsc),
            "--noEmit",
            "--strict",
            "--module",
            "NodeNext",
            "--moduleResolution",
            "NodeNext",
            "--lib",
            "ES2022,DOM",
            str(path),
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
