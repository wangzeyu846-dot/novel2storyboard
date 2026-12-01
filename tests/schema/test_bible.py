import copy
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from novel2storyboard.schema.bible import ProjectSettings, StoryBible
from novel2storyboard.schema.common import SCHEMA_VERSION

FIXTURES = Path(__file__).parent.parent / "fixtures"


def load_bible() -> dict:
    return json.loads((FIXTURES / "example_bible.json").read_text(encoding="utf-8"))


def assert_invalid(d: dict) -> None:
    with pytest.raises(ValidationError):
        StoryBible.model_validate(d)


def test_example_bible_is_valid():
    bible = StoryBible.model_validate(load_bible())
    assert bible.characters[0].name == "林晚"
    assert bible.characters[0].outfits[0].outfit_id == "C01-O01"
    assert bible.characters[1].outfits == []
    assert bible.locations[0].location_id == "L01"


def test_settings_defaults_are_portrait_and_8_seconds():
    settings = ProjectSettings()
    assert settings.aspect_ratio == "9:16"
    assert settings.max_shot_duration_sec == 8


def test_settings_can_be_omitted():
    d = load_bible()
    del d["settings"]
    assert StoryBible.model_validate(d).settings.max_shot_duration_sec == 8


@pytest.mark.parametrize("value", [0, -5])
def test_max_shot_duration_must_be_positive(value):
    d = load_bible()
    d["settings"]["max_shot_duration_sec"] = value
    assert_invalid(d)


@pytest.mark.parametrize("field", ["name", "role", "appearance", "default_outfit"])
def test_character_required_fields(field):
    d = load_bible()
    del d["characters"][0][field]
    assert_invalid(d)


def test_invalid_role_rejected():
    d = load_bible()
    d["characters"][0]["role"] = "主角"
    assert_invalid(d)


def test_unknown_field_rejected():
    d = load_bible()
    d["characters"][0]["age"] = 25
    assert_invalid(d)


def test_duplicate_character_id_rejected():
    d = load_bible()
    d["characters"].append(copy.deepcopy(d["characters"][0]))
    assert_invalid(d)


def test_duplicate_location_id_rejected():
    d = load_bible()
    d["locations"].append(copy.deepcopy(d["locations"][0]))
    assert_invalid(d)


def test_duplicate_outfit_id_within_character_rejected():
    d = load_bible()
    outfits = d["characters"][0]["outfits"]
    outfits.append(copy.deepcopy(outfits[0]))
    assert_invalid(d)


def test_infinite_max_shot_duration_rejected():
    # 上限是无穷大等于没有上限，而且存盘后会变成 null
    d = load_bible()
    d["settings"]["max_shot_duration_sec"] = float("inf")
    assert_invalid(d)


def test_bible_file_carries_schema_version():
    # 设定库单独存盘，也要带版本号，以后格式升级时才知道文件是哪一版
    assert StoryBible.model_validate(load_bible()).schema_version == SCHEMA_VERSION == "0.1"


def test_bible_requires_schema_version():
    d = load_bible()
    del d["schema_version"]
    assert_invalid(d)


def test_bible_schema_version_must_be_0_1():
    d = load_bible()
    d["schema_version"] = "0.2"
    assert_invalid(d)


def test_crowd_card_is_a_valid_extra_without_fixed_look():
    """无名的人用内置路人卡，不借有名角色的卡（ADR-023）。"""
    from novel2storyboard.schema import CROWD_CHARACTER_ID, CharacterRole, crowd_character, zh_label

    card = crowd_character()
    assert card.character_id == CROWD_CHARACTER_ID == "C00"
    assert card.role == CharacterRole.EXTRA and zh_label(card.role) == "群众"
    assert card.name == "路人"
    assert "无固定外貌" in card.appearance
