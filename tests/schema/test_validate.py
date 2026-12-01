import copy
import json
import re
from pathlib import Path

from novel2storyboard.schema.bible import StoryBible
from novel2storyboard.schema.episode import EpisodeDocument
from novel2storyboard.schema.parse import ValidationIssue
from novel2storyboard.schema.validate import validate_episode

FIXTURES = Path(__file__).parent.parent / "fixtures"
SOURCE = {2: 20}  # 第 2 章共 20 段


def load() -> tuple[dict, dict]:
    ep = json.loads((FIXTURES / "example_episode.json").read_text(encoding="utf-8"))
    bible = json.loads((FIXTURES / "example_bible.json").read_text(encoding="utf-8"))
    return ep, bible


def run(ep: dict, bible: dict, source=SOURCE) -> list[ValidationIssue]:
    return validate_episode(
        EpisodeDocument.model_validate(ep), StoryBible.model_validate(bible), source
    )


def codes(ep: dict, bible: dict, source=SOURCE) -> set[str]:
    return {i.code for i in run(ep, bible, source)}


def scene(ep: dict) -> dict:
    return ep["episode"]["scenes"][0]


def shot(ep: dict) -> dict:
    return scene(ep)["shots"][0]


def test_example_has_no_issues():
    ep, bible = load()
    assert run(ep, bible) == []


def test_unknown_character():
    ep, bible = load()
    shot(ep)["characters"][1]["character_id"] = "C99"
    issues = run(ep, bible)
    assert [i.code for i in issues] == ["unknown_character"]
    assert issues[0].where == "E01-S03-K05"
    assert "C99" in issues[0].message


def test_unknown_speaker():
    ep, bible = load()
    shot(ep)["dialogues"][0]["speaker_id"] = "C99"
    # 只报“不在角色卡中”；不再附带“改成画外音”的建议，那会把模型引向错误的修法
    assert codes(ep, bible) == {"unknown_speaker"}


def test_unknown_location():
    ep, bible = load()
    scene(ep)["location_id"] = "L99"
    issues = run(ep, bible)
    assert [i.code for i in issues] == ["unknown_location"]
    assert issues[0].where == "E01-S03"


def test_unknown_outfit():
    ep, bible = load()
    shot(ep)["characters"][0]["outfit_id"] = "C01-O99"
    assert codes(ep, bible) == {"unknown_outfit"}


def test_known_outfit_is_fine():
    ep, bible = load()
    shot(ep)["characters"][0]["outfit_id"] = "C01-O01"
    assert run(ep, bible) == []


def test_outfit_of_another_character_is_unknown():
    ep, bible = load()
    shot(ep)["characters"][1]["outfit_id"] = "C01-O01"  # C02 没有这套服饰
    assert codes(ep, bible) == {"unknown_outfit"}


def test_speaker_not_on_screen():
    ep, bible = load()
    shot(ep)["characters"] = shot(ep)["characters"][1:]  # 移除说话人 C01
    assert codes(ep, bible) == {"speaker_not_on_screen"}


def test_off_screen_speaker_is_fine():
    ep, bible = load()
    shot(ep)["characters"] = shot(ep)["characters"][1:]
    shot(ep)["dialogues"][0]["type"] = "off_screen"
    assert run(ep, bible) == []


def test_source_ref_paragraph_out_of_range():
    ep, bible = load()
    shot(ep)["source_ref"]["paragraphs"] = [14, 21]
    assert codes(ep, bible) == {"source_ref_out_of_range"}


def test_source_ref_chapter_missing():
    ep, bible = load()
    assert "source_ref_out_of_range" in codes(ep, bible, {1: 50})


def test_duration_exceeds_max_suggests_split():
    ep, bible = load()
    shot(ep)["duration_sec"] = 9
    issues = run(ep, bible)
    assert [i.code for i in issues] == ["duration_exceeds_max"]
    assert "建议拆分" in issues[0].message


def test_duration_limit_comes_from_settings():
    ep, bible = load()
    shot(ep)["duration_sec"] = 9
    bible["settings"]["max_shot_duration_sec"] = 10
    assert run(ep, bible) == []


def test_speech_exceeds_duration():
    ep, bible = load()
    shot(ep)["duration_sec"] = 3  # 13 个字约需 3.25 秒
    assert codes(ep, bible) == {"speech_exceeds_duration"}


def test_duplicate_shot_id_and_order():
    ep, bible = load()
    shots = scene(ep)["shots"]
    shots.append(copy.deepcopy(shots[0]))
    assert codes(ep, bible) == {"duplicate_id", "duplicate_order"}


def test_duplicate_scene_id_and_order():
    ep, bible = load()
    scenes = ep["episode"]["scenes"]
    scenes.append(copy.deepcopy(scenes[0]))
    assert {"duplicate_id", "duplicate_order"} <= codes(ep, bible)


def test_shot_id_must_match_scene():
    ep, bible = load()
    shot(ep)["shot_id"] = "E01-S04-K05"
    assert codes(ep, bible) == {"id_scene_mismatch"}


def test_scene_id_must_match_episode():
    ep, bible = load()
    scene(ep)["scene_id"] = "E02-S03"
    shot(ep)["shot_id"] = "E02-S03-K05"
    assert codes(ep, bible) == {"id_scene_mismatch"}


def test_all_messages_are_chinese():
    ep, bible = load()
    shot(ep)["characters"][0]["character_id"] = "C99"
    shot(ep)["duration_sec"] = 9
    scene(ep)["location_id"] = "L99"
    issues = run(ep, bible)
    assert len(issues) >= 3
    assert not any(re.search(r"[A-Za-z]+ [A-Za-z]+ [A-Za-z]+", i.message) for i in issues)
    assert all(any("一" <= ch <= "鿿" for ch in i.message) for i in issues)


def test_shot_chapter_must_belong_to_episode():
    # 模型把章节号写错：第 1 章在原文里存在、段落号也在范围内，但本集只改编第 2 章
    ep, bible = load()
    shot(ep)["source_ref"] = {"chapter": 1, "paragraphs": [14, 16]}
    issues = run(ep, bible, {1: 50, 2: 20})
    assert [i.code for i in issues] == ["source_ref_not_in_episode"]
    assert issues[0].where == "E01-S03-K05"


# ---- 以下是独立审查后补的测试：边界值，以及之前没有单独覆盖的规则 ----


def test_episode_source_chapter_must_exist_in_source():
    ep, bible = load()
    ep["episode"]["source_chapters"] = [2, 9]
    issues = run(ep, bible)
    assert [(i.code, i.where) for i in issues] == [("source_ref_out_of_range", "E01")]
    assert "第 9 章" in issues[0].message


def test_duration_equal_to_max_is_fine():
    ep, bible = load()
    shot(ep)["duration_sec"] = 8
    assert run(ep, bible) == []


def test_speech_time_equal_to_duration_is_fine():
    ep, bible = load()
    shot(ep)["duration_sec"] = 3.25  # 13 个字正好 3.25 秒
    assert run(ep, bible) == []


def test_last_paragraph_of_chapter_is_in_range():
    ep, bible = load()
    shot(ep)["source_ref"]["paragraphs"] = [14, 20]
    assert run(ep, bible) == []


def test_inner_monologue_speaker_may_be_off_screen():
    ep, bible = load()
    shot(ep)["characters"] = shot(ep)["characters"][1:]
    shot(ep)["dialogues"][0]["type"] = "inner"
    assert run(ep, bible) == []


def test_same_order_used_three_times_is_reported_once():
    ep, bible = load()
    shots = scene(ep)["shots"]
    for seq in (6, 7):
        extra = copy.deepcopy(shots[0])
        extra["shot_id"] = f"E01-S03-K{seq:02d}"
        shots.append(extra)
    assert [i.code for i in run(ep, bible)] == ["duplicate_order"]


def test_duplicate_shot_id_is_found_across_scenes():
    ep, bible = load()
    other = copy.deepcopy(scene(ep))
    other["scene_id"] = "E01-S04"
    other["order"] = 4
    ep["episode"]["scenes"].append(other)  # 第二个场次里的镜头仍叫 E01-S03-K05
    assert codes(ep, bible) == {"duplicate_id", "id_scene_mismatch"}
