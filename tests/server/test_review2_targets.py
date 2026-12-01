"""定位依据当前候选对象与核心位置，不依据旧数组或中文诊断猜测。"""

import pytest
from pydantic import ValidationError

from novel2storyboard.schema.common import ValidationIssue
from novel2storyboard.schema.episode import EpisodeDocument
from novel2storyboard.schema.fallback import PLACEHOLDER
from novel2storyboard.schema.parse import parse_episode_json, validation_error_issues

EPISODE = {"section": "episode", "episodeId": "E01"}
SHOT = {"section": "shot", "episodeId": "E01", "shotId": "E01-S01-K01"}


@pytest.fixture
def doc(finished):
    return finished[0].read("n5/E01", EpisodeDocument)


def locate(issues, doc, episode_id="E01"):
    from novel2storyboard.server.review2_targets import review2_issues

    return [item.model_dump() for item in review2_issues(issues, episode_id, doc)]


def issue(code, where="E01-S01-K01"):
    return ValidationIssue(code, where, "请检查本镜头；消息里的 E99-S99-K99 不是定位依据。")


def test_review2_targets_follow_current_shot(doc):
    doc.episode.scenes[0].shots.reverse()
    current = doc.episode.scenes[0].shots[0]
    current.duration_sec = 0
    with pytest.raises(ValidationError) as caught:
        EpisodeDocument.model_validate(doc.model_dump())
    errors = validation_error_issues(caught.value, EpisodeDocument)
    result = locate(errors, doc)
    assert len(result) == 1
    assert result[0]["where"] == "episode.scenes[0].shots[0].durationSec"
    assert result[0]["target"] == {
        **SHOT,
        "shotId": current.shot_id,
        "field": "durationSec",
    }


@pytest.mark.parametrize("code", ["episode_shot_missing", "episode_shot_ambiguous"])
def test_deleted_shot_targets_episode(doc, code):
    doc.episode.scenes[0].shots.pop(0)
    assert locate([issue(code)], doc)[0]["target"] == EPISODE


def test_unknown_line_targets_line_ids(doc):
    result = locate([issue("unknown_line_id")], doc)
    assert result[0]["code"] == "unknown_line_id"
    assert result[0]["target"] == {**SHOT, "field": "lineIds"}


@pytest.mark.parametrize(
    "code,where",
    [
        ("project_unreadable", "n5/E01"),
        ("missing_artifact", ""),
        ("invalid_json", ""),
        ("invalid_value", "episode.scenes[0].shots[0].summary"),
    ],
)
def test_unreadable_episode_has_no_guessed_shot(code, where):
    assert locate([issue(code, where)], None)[0]["target"] == EPISODE


@pytest.mark.parametrize("text", ["[]", "{}", '{"schema_version":"未知版本"}'])
def test_unreadable_document_root_errors_target_episode(text):
    candidate, errors = parse_episode_json(text)
    assert candidate is None and errors
    assert all(item["target"] == EPISODE for item in locate(errors, candidate))


@pytest.mark.parametrize(
    "code,field",
    [
        ("unknown_character", "characters"),
        ("unknown_outfit", "characters"),
        ("unknown_speaker", "dialogues"),
        ("duration_exceeds_max", "durationSec"),
        ("source_ref_out_of_range", "sourceRef"),
        ("source_ref_not_in_episode", "sourceRef"),
        ("speaker_not_on_screen", None),
        ("speech_exceeds_duration", None),
        ("needs_human", None),
        ("future_rule", None),
    ],
)
def test_core_issue_mapping_uses_stable_meaning(doc, code, field):
    expected = SHOT if field is None else {**SHOT, "field": field}
    assert locate([issue(code)], doc)[0]["target"] == expected


def test_placeholder_fields_are_recomputed_without_parsing_message(doc):
    shot = doc.episode.scenes[0].shots[0]
    shot.summary = PLACEHOLDER
    shot.characters[0].pose_position = PLACEHOLDER
    errors = [issue("placeholder"), issue("needs_human"), issue("placeholder")]
    result = locate(errors, doc)
    assert [item["target"] for item in result] == [
        {**SHOT, "field": "summary"},
        SHOT,
        {**SHOT, "field": "characters[0].posePosition"},
    ]
    assert [item["message"] for item in result] == [item.message for item in errors]
    # 不完整的问题列表没有可靠的逐项对应关系，不能把一条消息错绑另一字段。
    assert locate(errors[:1], doc)[0]["target"] == SHOT


@pytest.mark.parametrize(
    "path,field",
    [
        ("characters[0].expression", "characters[0].expression"),
        ("characters[0].outfit_id", "characters[0].outfitId"),
        ("characters[999].expression", "characters"),
        ("characters[0].expression.extra", "characters"),
        ("dialogues[0].text", "dialogues[0].text"),
        ("line_ids[0]", "lineIds[0]"),
        ("line_ids[999]", "lineIds"),
        ("source_ref.chapter", "sourceRef.chapter"),
        ("source_ref.paragraphs[0]", "sourceRef"),
        ("status", None),
    ],
)
def test_nested_paths_are_bounded_by_current_candidate(doc, path, field):
    from novel2storyboard.schema.episode import Dialogue

    doc.episode.scenes[0].shots[0].dialogues = [
        Dialogue(type="narration", text="夜深了。", speaker_id=None)
    ]
    result = locate([issue("invalid_value", f"episode.scenes[0].shots[0].{path}")], doc)
    assert result[0]["target"] == (SHOT if field is None else {**SHOT, "field": field})


@pytest.mark.parametrize(
    "change",
    ["duplicate_shot", "duplicate_scene", "foreign_shot", "wrong_scene", "foreign_episode"],
)
def test_ambiguous_or_mismatched_identity_falls_back_to_episode(doc, change):
    scene = doc.episode.scenes[0]
    if change == "duplicate_shot":
        doc.episode.scenes[-1].shots.append(scene.shots[0].model_copy(deep=True))
    elif change == "duplicate_scene":
        doc.episode.scenes.append(scene.model_copy(deep=True))
    elif change == "foreign_shot":
        scene.shots[0].shot_id = "E02-S01-K01"
    elif change == "wrong_scene":
        scene.scene_id = "E01-S99"
    else:
        doc.episode.episode_id = "E02"
    path = "episode.scenes[0].shots[0].summary"
    assert locate([issue("invalid_value", path)], doc)[0]["target"] == EPISODE


@pytest.mark.parametrize(
    "code,where",
    [
        ("duplicate_id", "E01-S01-K01"),
        ("duplicate_order", "E01-S01"),
        ("id_scene_mismatch", "E01-S01-K01"),
        ("unknown_location", "E01-S01"),
        ("source_ref_out_of_range", "E01"),
        ("stale", "n4/E01"),
        ("review1_not_current", "E01"),
        ("invalid_value", "episode.scenes[999].shots[0]"),
        ("invalid_value", "episode.scenes[0].shots[-1].summary"),
        ("invalid_value", "episode.scenes[0].shots[9007199254740992].summary"),
    ],
)
def test_episode_and_scene_problems_do_not_guess_shot(doc, code, where):
    assert locate([issue(code, where)], doc)[0]["target"] == EPISODE


@pytest.mark.parametrize("code", ["project_busy", "read_only_example", "storage_error"])
def test_service_errors_have_explicit_null_target(doc, code):
    assert locate([issue(code)], doc)[0]["target"] is None


def test_unsafe_and_unknown_locations_are_not_guessed_or_echoed(doc):
    private = "/Users/虚构私有目录/作品"
    errors = [ValidationIssue("invalid_value", private, f"读取失败：{private}")]
    result = locate(errors, doc, episode_id=private)
    assert result[0]["target"] is None
    assert private not in str(result)
    assert locate([issue("future_rule", "unrelated")], doc)[0]["target"] is None
    assert (
        locate([issue("invalid_value", "n5/E02.episode.scenes[0].shots[0]")], doc)[0]["target"]
        is None
    )
