import json
from pathlib import Path

from novel2storyboard.schema import (
    PLACEHOLDER,
    Dialogue,
    EpisodeDocument,
    ShotCharacter,
    SourceRef,
    StoryBible,
    make_fallback_shot,
    validate_episode,
)

FIXTURES = Path(__file__).parent.parent / "fixtures"
LINE = Dialogue(type="dialogue", speaker_id="C01", text="这封信，你打算瞒我到什么时候？")  # 13 字
LIN_WAN = ShotCharacter(character_id="C01", expression="愤怒", pose_position="站在门口")


def make(**overrides):
    kwargs = {
        "shot_id": "E01-S03-K05",
        "order": 5,
        "source_ref": SourceRef(chapter=2, paragraphs=(14, 16)),
        "source_excerpt": "林晚推门而入……",
        "reasons": ["连续 2 次输出不合格：缺少 keyframe"],
    }
    kwargs.update(overrides)
    return make_fallback_shot(**kwargs)


def test_fallback_uses_safe_defaults():
    shot = make()
    assert (shot.shot_size, shot.camera_angle, shot.camera_movement, shot.beat) == (
        "medium",
        "eye_level",
        "static",
        "setup",
    )
    assert shot.keyframe == shot.action == shot.summary == PLACEHOLDER == "【待人工补充】"
    assert shot.characters == [] and shot.dialogues == []


def test_fallback_is_flagged_for_human():
    shot = make()
    assert shot.status == "needs_human"
    assert shot.edited_by_human is False


def test_fallback_issues_carry_reasons_then_source_excerpt():
    shot = make(reasons=["原因一", "原因二"])
    assert shot.issues == ["原因一", "原因二", "原文：林晚推门而入……"]


def test_fallback_keeps_identity_fields():
    shot = make()
    assert shot.shot_id == "E01-S03-K05"
    assert shot.order == 5
    assert shot.source_ref.paragraphs == (14, 16)


def test_fallback_duration_without_dialogue_is_3_seconds():
    assert make().duration_sec == 3


def test_fallback_duration_rounds_speech_time_up():
    assert make(characters=[LIN_WAN], dialogues=[LINE]).duration_sec == 4  # 3.25 秒向上取整


def test_fallback_duration_is_at_least_1_second():
    short = Dialogue(type="dialogue", speaker_id="C01", text="嗯")
    assert make(characters=[LIN_WAN], dialogues=[short]).duration_sec == 1


def test_fallback_shot_passes_cross_validation():
    # 保底镜头放回剧集后，除了“需人工处理”的标记外，不应再触发任何校验问题
    ep = json.loads((FIXTURES / "example_episode.json").read_text(encoding="utf-8"))
    bible = json.loads((FIXTURES / "example_bible.json").read_text(encoding="utf-8"))
    doc = EpisodeDocument.model_validate(ep)
    doc.episode.scenes[0].shots[0] = make(characters=[LIN_WAN], dialogues=[LINE])
    assert validate_episode(doc, StoryBible.model_validate(bible), {2: 20}) == []
