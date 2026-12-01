import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from novel2storyboard.schema.episode import Dialogue, EpisodeDocument

FIXTURES = Path(__file__).parent.parent / "fixtures"


def load_example() -> dict:
    return json.loads((FIXTURES / "example_episode.json").read_text(encoding="utf-8"))


def first_scene(d: dict) -> dict:
    return d["episode"]["scenes"][0]


def first_shot(d: dict) -> dict:
    return first_scene(d)["shots"][0]


def assert_invalid(d: dict) -> None:
    with pytest.raises(ValidationError):
        EpisodeDocument.model_validate(d)


def test_spec_example_is_valid():
    doc = EpisodeDocument.model_validate(load_example())
    shot = doc.episode.scenes[0].shots[0]
    assert shot.shot_id == "E01-S03-K05"
    assert shot.shot_size == "close"
    assert shot.source_ref.paragraphs == (14, 16)


def test_unknown_field_rejected():
    d = load_example()
    first_shot(d)["prompt"] = "xxx"
    assert_invalid(d)


def test_chinese_enum_value_rejected():
    d = load_example()
    first_shot(d)["shot_size"] = "特写"
    assert_invalid(d)


@pytest.mark.parametrize(
    "value,ok", [(0, False), (-1, False), (0.2, False), (1, True), (5.5, True)]
)
def test_duration_bounds(value, ok):
    d = load_example()
    first_shot(d)["duration_sec"] = value
    if ok:
        EpisodeDocument.model_validate(d)
    else:
        assert_invalid(d)


def test_summary_over_30_chars_rejected():
    d = load_example()
    first_shot(d)["summary"] = "字" * 31
    assert_invalid(d)


def test_summary_of_exactly_30_chars_accepted():
    d = load_example()
    first_shot(d)["summary"] = "字" * 30
    EpisodeDocument.model_validate(d)


def test_synopsis_over_150_chars_rejected():
    # 硬上限 150 字；100～150 字只在分集计划检查里提示（ADR-021）
    d = load_example()
    d["episode"]["synopsis"] = "字" * 151
    assert_invalid(d)


@pytest.mark.parametrize("field", ["keyframe", "action", "summary"])
def test_blank_required_text_rejected(field):
    d = load_example()
    first_shot(d)[field] = "   "
    assert_invalid(d)


def test_duplicate_character_in_shot_rejected():
    d = load_example()
    chars = first_shot(d)["characters"]
    chars.append(dict(chars[0]))
    assert_invalid(d)


def test_shot_without_characters_is_valid_empty_shot():
    # 空镜：没有角色出镜，也没有台词
    d = load_example()
    first_shot(d)["characters"] = []
    del first_shot(d)["dialogues"]
    doc = EpisodeDocument.model_validate(d)
    assert doc.episode.scenes[0].shots[0].dialogues == []


@pytest.mark.parametrize("text", ["", "   ", "……！？"])
def test_dialogue_without_speech_chars_rejected(text):
    with pytest.raises(ValidationError):
        Dialogue(type="dialogue", speaker_id="C01", text=text)


def test_narration_must_have_no_speaker():
    with pytest.raises(ValidationError):
        Dialogue(type="narration", speaker_id="C01", text="那年冬天很冷")
    Dialogue(type="narration", speaker_id=None, text="那年冬天很冷")


@pytest.mark.parametrize("dialogue_type", ["dialogue", "inner", "off_screen"])
def test_non_narration_requires_speaker(dialogue_type):
    with pytest.raises(ValidationError):
        Dialogue(type=dialogue_type, speaker_id=None, text="你好")


def test_source_ref_range_must_be_ordered():
    d = load_example()
    first_shot(d)["source_ref"]["paragraphs"] = [16, 14]
    assert_invalid(d)


def test_source_ref_paragraph_starts_at_1():
    d = load_example()
    first_shot(d)["source_ref"]["paragraphs"] = [0, 3]
    assert_invalid(d)


def test_scene_needs_at_least_one_shot():
    d = load_example()
    first_scene(d)["shots"] = []
    assert_invalid(d)


def test_episode_needs_at_least_one_scene():
    d = load_example()
    d["episode"]["scenes"] = []
    assert_invalid(d)


def test_schema_version_must_be_0_1():
    d = load_example()
    d["schema_version"] = "0.2"
    assert_invalid(d)


def test_infinite_duration_rejected():
    # 无穷大存盘后会变成 null，文件就读不回来了
    d = load_example()
    first_shot(d)["duration_sec"] = float("inf")
    assert_invalid(d)


def test_narration_speaker_error_tells_model_to_use_null():
    with pytest.raises(ValidationError) as exc_info:
        Dialogue(type="narration", speaker_id="C01", text="那年冬天很冷")
    assert "null" in str(exc_info.value)


# ---- 以下是独立审查后补的测试：顺序号和章节号从 1 开始、边界值、可选字段 ----


def test_shot_order_starts_at_1():
    d = load_example()
    first_shot(d)["order"] = 0
    assert_invalid(d)


def test_scene_order_starts_at_1():
    d = load_example()
    first_scene(d)["order"] = 0
    assert_invalid(d)


def test_source_ref_chapter_starts_at_1():
    d = load_example()
    first_shot(d)["source_ref"]["chapter"] = 0
    assert_invalid(d)


@pytest.mark.parametrize("chapters", [[], [0]])
def test_episode_needs_at_least_one_valid_source_chapter(chapters):
    d = load_example()
    d["episode"]["source_chapters"] = chapters
    assert_invalid(d)


def test_source_ref_may_point_to_a_single_paragraph():
    d = load_example()
    first_shot(d)["source_ref"]["paragraphs"] = [14, 14]
    EpisodeDocument.model_validate(d)


def test_synopsis_of_exactly_150_chars_accepted():
    d = load_example()
    d["episode"]["synopsis"] = "字" * 150
    EpisodeDocument.model_validate(d)


def test_optional_fields_can_be_omitted():
    d = load_example()
    del first_scene(d)["weather_lighting"]
    del first_shot(d)["dialogues"][0]["emotion"]
    assert "outfit_id" not in first_shot(d)["characters"][0]
    doc = EpisodeDocument.model_validate(d)
    assert doc.episode.scenes[0].weather_lighting is None


def test_shot_line_ids_optional():
    """旧分镜没有 line_ids 也合法；写上之后存读一致（ADR-028）。"""
    d = load_example()
    assert EpisodeDocument.model_validate(d).episode.scenes[0].shots[0].line_ids is None
    first_shot(d)["line_ids"] = ["E01-L001"]
    doc = EpisodeDocument.model_validate(d)
    assert doc.episode.scenes[0].shots[0].line_ids == ["E01-L001"]
    again = EpisodeDocument.model_validate_json(doc.model_dump_json())
    assert again.episode.scenes[0].shots[0].line_ids == ["E01-L001"]
