"""合同用真实假模型产物验证，防止服务 JSON 与页面类型各说各话。"""

import json
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import TypeAdapter, ValidationError

from novel2storyboard.pipeline.nodes.n1_understand import Importance
from novel2storyboard.pipeline.nodes.n2_bible import Basis
from novel2storyboard.pipeline.nodes.n4_script import LineType
from novel2storyboard.schema import enums
from novel2storyboard.server import models, read_models, shot_models
from novel2storyboard.server.dto import Issue
from novel2storyboard.server.errors import validation_issues

ROOT = Path(__file__).parents[2]


def test_m1_dtos_match_contract_examples(contract_examples):
    wire = {name: dto.model_dump(mode="json") for name, dto in contract_examples.items()}
    assert wire["AdaptationParameters"] == {
        "durationSec": [60, 90],
        "shots": [15, 25],
        "aspectRatio": "9:16",
        "styleNote": "",
        "maxCostPerRun": 10,
    }
    quote = wire["CostQuote"]
    assert quote["scope"] == "review1"
    assert quote["calls"] == sum(line["calls"] for line in quote["lines"]) == 5
    event = wire["JobStreamMessage"]["event"]
    assert event["snapshot"]["state"] == "stop_requested"
    assert event["snapshot"]["currentKey"] == "n1/ch01"
    assert wire["RemovalResult"] == {
        "removed": True,
        "message": "文件仍保留在应用数据目录。",
    }
    unavailable = {"available": False, "message": "这一集还没生成。"}
    for snapshot in (read_models.EpisodeSnapshot, shot_models.ScriptSnapshot):
        assert (
            TypeAdapter(snapshot).dump_python(
                TypeAdapter(snapshot).validate_python(unavailable), mode="json"
            )
            == unavailable
        )


def test_nested_snapshots_use_camel_case_without_changing_stored_models(contract_examples):
    def check_keys(value):
        if isinstance(value, dict):
            for key, child in value.items():
                assert "_" not in key, key
                check_keys(child)
        elif isinstance(value, list):
            for child in value:
                check_keys(child)

    for dto in contract_examples.values():
        check_keys(dto.model_dump(mode="json"))
    review = contract_examples["Review1Snapshot"].model_dump(mode="json")
    assert review["characters"][0]["unsupported"] == {"defaultOutfit": ["没有出处的衣着"]}
    assert review["issues"][0]["where"] == "n1/ch01.plotPoints[0].plotPointId"
    assert "plotPointId" in review["chapters"][0]["points"][0]
    episode = contract_examples["EpisodeSnapshot"]
    card = episode.model_dump(mode="json")["shots"][0]
    assert card["sceneNo"] == 1
    names = episode.model_dump(mode="json")["characterNames"]
    assert "C00" in names and len(names) > 1
    assert contract_examples["ScriptSnapshot"].model_dump(mode="json")["characterNames"] == names
    assert card["placeholders"] == ["characters[0].posePosition"]
    assert {"shotSize", "durationSec", "sourceRef", "editedByHuman"} <= card["shot"].keys()
    assert "plotPoints" in card["trace"]
    # 内部模型不改名，已有落盘格式和枚举值不受别名影响。
    assert "shot_id" in episode.model_dump(by_alias=False)["shots"][0]["shot"]
    assert card["shot"]["shotSize"] in {item.value for item in enums.ShotSize}
    script = contract_examples["ScriptSnapshot"].model_dump(mode="json")["script"]
    assert script["formatVersion"] == "0.1"
    assert "plotPointId" in script["scenes"][0]["lines"][0]


@pytest.mark.parametrize(
    "field,value",
    [
        ("durationSec", [90, 60]),
        ("durationSec", [0, 90]),
        ("durationSec", [60, float("inf")]),
        ("shots", [15, 2]),
        ("shots", [1.5, 25]),
        ("shots", [True, 25]),
        ("maxCostPerRun", float("nan")),
        ("maxCostPerRun", -1),
        ("aspectRatio", "4:3"),
    ],
)
def test_parameter_errors_use_chinese_and_camel_case(field, value):
    with pytest.raises(ValidationError) as caught:
        models.CreateProjectInput.model_validate(
            {
                "name": "测试作品",
                "previewId": "preview_1",
                "parameters": {field: value},
            }
        )
    issues = validation_issues(caught.value)
    assert issues
    assert all(issue.where.startswith(f"parameters.{field}") for issue in issues)
    assert all(any("\u4e00" <= c <= "\u9fff" for c in issue.message) for issue in issues)


def test_request_union_and_error_boundary_do_not_echo_input():
    adapter = TypeAdapter(models.QuoteRequest)
    assert adapter.validate_python({"action": "rerun", "key": "n5/E01"}).key == "n5/E01"
    for request in [{"action": "rerun"}, {"action": "run", "key": "n5/E01"}]:
        with pytest.raises(ValidationError):
            adapter.validate_python(request)
    private = "/Users/秘密目录/虚构密钥.txt"
    with pytest.raises(ValidationError) as caught:
        models.CreateProjectInput.model_validate(
            {
                "name": "测试作品",
                "previewId": "preview_1",
                "parameters": {"maxCostPerRun": private},
                private: private,
            }
        )
    response = models.ApiFailure(issues=validation_issues(caught.value))
    assert private not in response.model_dump_json()
    assert response.issues[0].where == "parameters.maxCostPerRun"
    issue = Issue(code="stale", where="n5/E01", message="需要重新生成。")
    assert issue.where == "n5/E01"


def test_field_paths_leave_identifiers_messages_and_codes_untouched():
    examples = {
        "设定库草稿：characters[0].default_outfit": "设定库草稿：characters[0].defaultOutfit",
        "scenes[0].lines[0].speaker_id": "scenes[0].lines[0].speakerId",
        "E01-S01-001": "E01-S01-001",
        "n5/E01": "n5/E01",
        "整体": "整体",
        "": "",
    }
    for internal, external in examples.items():
        issue = Issue(code="missing_field", where=internal, message="保留 plot_point_id 原文。")
        assert issue.model_dump() == {
            "code": "missing_field",
            "where": external,
            "message": "保留 plot_point_id 原文。",
        }


def test_nullable_values_and_independent_edit_markers_survive(contract_examples):
    card = contract_examples["EpisodeSnapshot"].shots[0].model_copy(deep=True)
    card.edited = True
    card.shot.edited_by_human = False
    card.shot.line_ids = None
    card.trace.approximate = True
    card.shot.characters[0].outfit_id = None
    card.shot.dialogues = [
        shot_models.Dialogue(
            type="narration",
            speaker_id=None,
            text="天亮了。",
            emotion=None,
        )
    ]
    wire = card.model_dump(mode="json")
    assert wire["edited"] is True and wire["shot"]["editedByHuman"] is False
    assert wire["shot"]["lineIds"] is None and wire["trace"]["approximate"] is True
    assert wire["shot"]["characters"][0]["outfitId"] is None
    assert wire["shot"]["dialogues"][0]["speakerId"] is None
    assert wire["shot"]["dialogues"][0]["emotion"] is None
    script = contract_examples["ScriptSnapshot"].script.model_copy(deep=True)
    script.scenes[0].weather_lighting = None
    assert script.model_dump()["scenes"][0]["weatherLighting"] is None
    review = contract_examples["Review1Snapshot"].model_copy(deep=True)
    review.characters[0].card.personality = None
    review.chapters[0].title = ""
    review.chapters[0].points[0].location = None
    review.dropped = [
        read_models.DroppedPoint(
            plot_point_id="P01",
            summary="",
            decision="drop",
            merged_into=None,
            reason=None,
        )
    ]
    view = review.model_dump()
    assert view["characters"][0]["card"]["personality"] is None
    assert view["chapters"][0]["title"] == ""
    assert view["chapters"][0]["points"][0]["location"] is None
    assert view["dropped"][0]["mergedInto"] is None and view["dropped"][0]["reason"] is None


def test_python_examples_compile_against_typescript_contract(
    contract_examples, review1_changes, tmp_path
):
    tsc = ROOT / "desktop/node_modules/.bin/tsc"
    if sys.platform != "darwin" or not tsc.exists():
        pytest.skip("合同跨语言检查在 Mac 执行；不得在 Linux 使用共享的 Mac node_modules。")
    names = list(dict.fromkeys(name.split("<")[0] for name in contract_examples))
    names.extend(
        [
            "AvailableEpisode",
            "AvailableScript",
            "ShotCard",
            "M2API",
            "Review1Change",
            "Review1Target",
        ]
    )
    path = (ROOT / "desktop/shared/contracts.js").as_posix()
    lines = [f"import type {{ {', '.join(names)} }} from {json.dumps(path)};"]
    lines += [
        f"const sample{n} = {dto.model_dump_json()} satisfies {name};"
        for n, (name, dto) in enumerate(contract_examples.items())
    ]
    lines += [
        f"const change{n} = {json.dumps(change, ensure_ascii=False)} satisfies Review1Change;"
        for n, change in enumerate(review1_changes)
    ]
    # 枚举必须双向相等；仅检查一个示例无法发现合同多写或漏写选项。
    enum_names = [
        "ShotSize",
        "CameraAngle",
        "CameraMovement",
        "Beat",
        "TimeOfDay",
        "DialogueType",
        "ShotStatus",
        "CharacterRole",
    ]
    enum_types = {name: getattr(enums, name) for name in enum_names}
    enum_types.update(Importance=Importance, Basis=Basis, LineType=LineType)
    path = (ROOT / "desktop/shared/read-models.js").as_posix()
    lines.append(f"import type {{ {', '.join(enum_types)} }} from {json.dumps(path)};")
    lines += ["type Equal<A, B> = [A] extends [B] ? ([B] extends [A] ? true : false) : false;"]
    for name, enum_type in enum_types.items():
        values = " | ".join(json.dumps(item.value) for item in enum_type)
        lines.append(f"const check{name}: Equal<{name}, {values}> = true;")
    lines += [
        'const editSignature: Equal<M2API["editReview1"], (projectId:string, change:Review1Change) => Promise<ApiResult<Review1Snapshot>>> = true;',
        'const approveSignature: Equal<M2API["approveReview1"], (projectId:string) => Promise<ApiResult<ProjectOverview>>> = true;',
        'const target = {section:"characters",characterId:"C01",field:"defaultOutfit"} satisfies Review1Target;',
        "const explicitReason = {...change5,reason:null} satisfies Review1Change;",
        "// @ts-expect-error 定位字段只接受所属卡片的公开字段。",
        'const badTarget: Review1Target = {section:"characters",field:"plotPointIds"};',
        "// @ts-expect-error 修改操作不接受藏在 values 中的卡片编号。",
        'const badChange: Review1Change = {...change2,values:{...change2.values,characterId:"C99"}};',
        'const episodeNames: Equal<AvailableEpisode["characterNames"], Record<string,string>> = true;',
        'const scriptNames: Equal<AvailableScript["characterNames"], Record<string,string>> = true;',
        'const sceneNo: Equal<ShotCard["sceneNo"], number> = true;',
        'const absentEpisode = {available: false, message: "尚未生成"} satisfies EpisodeSnapshot;',
        'const absentScript = {available: false, message: "尚未生成"} satisfies ScriptSnapshot;',
        "// @ts-expect-error 合同不接受旧字段名。",
        "const bad: AdaptationParameters = {duration_sec: [60, 90]};",
    ]
    example = tmp_path / "contract-examples.mts"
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
