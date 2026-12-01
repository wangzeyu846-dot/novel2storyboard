"""分镜编辑只接收公开字段，Python 真实 DTO 必须符合页面合同。"""

import json
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

from novel2storyboard.schema import enums
from novel2storyboard.server.dto import Issue

ROOT = Path(__file__).parents[2]


@pytest.fixture
def values():
    return {
        "summary": "林晚推开门",
        "shotSize": "medium",
        "cameraAngle": "eye_level",
        "cameraMovement": "push_in",
        "beat": "setup",
        "keyframe": "林晚站在门边",
        "action": "推门 → 向屋内看",
        "durationSec": 3,
        "characters": [{"characterId": "C01", "expression": "平静", "posePosition": "门边"}],
        "dialogues": ["有人吗？"],
    }


def parse_values(payload):
    from novel2storyboard.server.review2_models import ShotEditValues

    return ShotEditValues.model_validate(payload)


def test_edit_values_round_trip_camel_case(values):
    parsed = parse_values(values)
    assert parsed.model_dump(mode="json") == values
    assert parsed.model_dump(by_alias=False)["characters"][0]["pose_position"] == "门边"
    for key in values:
        with pytest.raises(ValidationError):
            parse_values({name: value for name, value in values.items() if name != key})


@pytest.mark.parametrize("duration", [True, "3"])
def test_duration_rejects_non_numeric_json(values, duration):
    with pytest.raises(ValidationError):
        parse_values({**values, "durationSec": duration})


@pytest.mark.parametrize("duration", [3, 3.5])
def test_duration_accepts_json_numbers(values, duration):
    assert parse_values({**values, "durationSec": duration}).duration_sec == duration


@pytest.mark.parametrize(
    "field,value",
    [
        ("shotId", "E99-S01-K01"),
        ("order", 2),
        ("sourceRef", {}),
        ("lineIds", []),
        ("status", "approved"),
        ("issues", []),
        ("editedByHuman", False),
        ("filePath", "/private/虚构文件"),
        ("revision", "旧表单"),
        ("shotSize", "unknown"),
        ("cameraAngle", "unknown"),
        ("cameraMovement", "unknown"),
        ("beat", "unknown"),
        ("durationSec", float("inf")),
        ("durationSec", float("nan")),
        ("durationSec", 0),
        ("summary", ""),
        ("summary", "长" * 31),
        ("dialogues", [{"text": "你好"}]),
        ("characters", [{"characterId": "C01", "expression": "平静"}]),
    ],
)
def test_edit_values_reject_hidden_fields_and_invalid_shape(values, field, value):
    with pytest.raises(ValidationError):
        parse_values({**values, field: value})


@pytest.mark.parametrize("field", ["outfitId", "speakerId", "type", "emotion"])
def test_character_values_do_not_accept_hidden_metadata(values, field):
    values["characters"][0][field] = "任意值"
    with pytest.raises(ValidationError):
        parse_values(values)


def test_dto_leaves_business_checks_and_dialogue_count_to_core(values):
    values.update(summary="【待人工补充】", durationSec=999, dialogues=[])
    values["characters"][0]["characterId"] = "未知角色"
    values["characters"] *= 2
    assert parse_values(values).model_dump(mode="json") == values
    values["dialogues"] = ["第一句", "第二句", "第三句"]
    assert parse_values(values).dialogues == values["dialogues"]


@pytest.mark.parametrize(
    "target",
    [
        {"section": "episode", "episodeId": "E01"},
        {"section": "shot", "episodeId": "E01", "shotId": "E01-S01-K01"},
    ],
)
def test_review2_targets_round_trip(target):
    payload = {"code": "invalid_value", "where": "E01", "message": "请检查。", "target": target}
    assert Issue.model_validate(payload).model_dump() == payload


@pytest.mark.parametrize(
    "field",
    [
        "summary",
        "shotSize",
        "cameraAngle",
        "cameraMovement",
        "beat",
        "keyframe",
        "action",
        "durationSec",
        "characters",
        "dialogues",
        "lineIds",
        "sourceRef",
        "characters[0].characterId",
        "characters[1].outfitId",
        "characters[2].expression",
        "characters[3].posePosition",
        "dialogues[0].type",
        "dialogues[1].speakerId",
        "dialogues[2].text",
        "dialogues[3].emotion",
        "lineIds[0]",
        "sourceRef.chapter",
        "sourceRef.paragraphs",
        "lineIds[9007199254740991]",
    ],
)
def test_review2_target_field_whitelist(field):
    test_review2_targets_round_trip(
        {"section": "shot", "episodeId": "E01", "shotId": "E01-S01-K01", "field": field}
    )


@pytest.mark.parametrize(
    "extra",
    [
        {"field": "duration_sec"},
        {"field": "../../密钥"},
        {"field": "status"},
        {"field": "characters[-1].expression"},
        {"field": "characters[0].secret"},
        {"field": "lineIds[9007199254740992]"},
        {"field": "sourceRef.paragraphs[0]"},
        {"episodeId": "/private/作品"},
        {"shotId": "E02-S01-K01"},
        {"section": "episode"},
        {"shotId": None, "field": "summary"},
    ],
)
def test_review2_target_rejects_unreliable_fields(extra):
    target = {"section": "shot", "episodeId": "E01", "shotId": "E01-S01-K01", **extra}
    with pytest.raises(ValidationError):
        Issue(code="invalid_value", where="E01", message="请检查。", target=target)


def test_m3_python_examples_compile_against_typescript(values, contract_examples, tmp_path):
    tsc = ROOT / "desktop/node_modules/.bin/tsc"
    if sys.platform != "darwin" or not tsc.exists():
        pytest.skip("跨语言合同检查在 Mac 执行，不使用 Linux 的共享 node_modules。")
    parsed = parse_values(values)
    snapshot = contract_examples["EpisodeSnapshot"].model_copy(deep=True)
    snapshot.warnings = ["分镜台词与当前剧本不同，请确认。"]
    quote = contract_examples["CostQuote"].model_copy(deep=True)
    quote.human_changes = ["第 1 集 · 第 1 场 · 镜 02", "第 1 集 · 第 2 场 · 镜 03（已删除）"]
    names = "M0API,M1API,M2API,M3API,M4API,JingshuAPI,ApiResult,EpisodeSnapshot,ShotEditValues,Review2Target,CostQuote,Issue"
    lines = [
        f"import type {{ {names} }} from {json.dumps(str(ROOT / 'desktop/shared/contracts.js'))};",
        f"import type {{ ShotSize,CameraAngle,CameraMovement,Beat }} from {json.dumps(str(ROOT / 'desktop/shared/read-models.js'))};",
        "type Equal<A,B> = [A] extends [B] ? ([B] extends [A] ? true : false) : false;",
        f"const values = {parsed.model_dump_json()} satisfies ShotEditValues;",
        f"const snapshot = {snapshot.model_dump_json()} satisfies EpisodeSnapshot;",
        f"const quote = {quote.model_dump_json()} satisfies CostQuote;",
        "type M3Scope = Omit<JingshuAPI,keyof M4API>;",
        "const oldAPI: Equal<Omit<M3Scope,keyof M3API>, M0API & M1API & M2API> = true;",
        "const allAPI: Equal<M3Scope,M0API & M1API & M2API & M3API> = true;",
        'const methods: Equal<keyof M3API,"editEpisodeShot"|"markShotHandled"|"deleteEpisodeShot"|"approveEpisode"> = true;',
        'const edit: Equal<M3API["editEpisodeShot"],(projectId:string,episodeId:string,shotId:string,values:ShotEditValues)=>Promise<ApiResult<EpisodeSnapshot>>> = true;',
        'const approve: Equal<M3API["approveEpisode"],(projectId:string,episodeId:string)=>Promise<ApiResult<EpisodeSnapshot>>> = true;',
        'const fields: Equal<keyof ShotEditValues,"summary"|"shotSize"|"cameraAngle"|"cameraMovement"|"beat"|"keyframe"|"action"|"durationSec"|"characters"|"dialogues"> = true;',
        'const characters: Equal<ShotEditValues["characters"][number],{characterId:string;expression:string;posePosition:string}> = true;',
        'const dialogues: Equal<ShotEditValues["dialogues"],string[]> = true;',
        'const target = {section:"shot",episodeId:"E01",shotId:"E01-S01-K01",field:"characters[0].expression"} satisfies Review2Target;',
        'const missing = {section:"episode",episodeId:"E01"} satisfies Review2Target;',
        'const oldIssue = {code:"old",where:"review1",message:"提示"} satisfies Issue;',
        "const nullIssue = {...oldIssue,target:null} satisfies Issue;",
        "const newIssue = {...oldIssue,target} satisfies Issue;",
        "// @ts-expect-error 不接受受保护字段。",
        "const badValues: ShotEditValues = {...values,order:2};",
        "// @ts-expect-error 不接受蛇形字段或任意定位路径。",
        'const badTarget: Review2Target = {...target,field:"duration_sec"};',
    ]
    for method in ("markShotHandled", "deleteEpisodeShot"):
        lines.append(
            f'const {method}: Equal<M3API["{method}"],(projectId:string,episodeId:string,shotId:string)=>Promise<ApiResult<EpisodeSnapshot>>> = true;'
        )
    for name, field in [
        ("ShotSize", "shotSize"),
        ("CameraAngle", "cameraAngle"),
        ("CameraMovement", "cameraMovement"),
        ("Beat", "beat"),
    ]:
        choices = "|".join(json.dumps(item.value) for item in getattr(enums, name))
        lines.append(f'const {field}: Equal<ShotEditValues["{field}"],{choices}> = true;')
    example = tmp_path / "m3-contract.mts"
    example.write_text("\n".join(lines), encoding="utf-8")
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
            str(example),
        ],
        cwd=tmp_path,
        text=True,
        capture_output=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
