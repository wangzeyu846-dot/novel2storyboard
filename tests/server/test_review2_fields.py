"""保留旧界面的角色、台词与降级保存行为；格式和跨对象问题交核心。"""

import pytest

from novel2storyboard.pipeline.episode_io import load_episode
from novel2storyboard.pipeline.store import BIBLE, Status
from novel2storyboard.schema import StoryBible
from novel2storyboard.schema.enums import Beat, CameraAngle, CameraMovement, ShotSize, ShotStatus
from novel2storyboard.server.review2_models import ShotCharacterValues


def saved_shot(store, shot_id):
    return next(
        s
        for scene in load_episode(store, "n5/E01").episode.scenes
        for s in scene.shots
        if s.shot_id == shot_id
    )


def test_edit_maps_all_scalar_fields_and_preserves_metadata(board_edit, apply_review2):
    store, _, target, values = board_edit
    values.summary = "作者概括"
    values.shot_size = ShotSize.CLOSE_UP
    values.camera_angle = CameraAngle.LOW
    values.camera_movement = CameraMovement.PAN
    values.beat = Beat.EMOTION
    values.keyframe = "作者的关键画面"
    values.action = "转身 → 停下"
    values.duration_sec = 6.5
    assert apply_review2("edit", store, target.shot_id, values) == []
    expected = target.model_dump()
    expected.update(
        summary="作者概括",
        shot_size="close_up",
        camera_angle="low",
        camera_movement="pan",
        beat="emotion",
        keyframe="作者的关键画面",
        action="转身 → 停下",
        duration_sec=6.5,
    )
    assert saved_shot(store, target.shot_id).model_dump() == expected


def test_existing_character_keeps_outfit_and_new_character_uses_defaults(board_edit, apply_review2):
    store, doc, target, values = board_edit
    # 有效服饰变体来自设定库，保存不能把它清空或改成默认服饰。
    bible = store.read(BIBLE, StoryBible)
    old = target.characters[0]
    card = next(c for c in bible.characters if c.character_id == old.character_id)
    from novel2storyboard.schema.bible import Outfit

    card.outfits.append(Outfit(outfit_id="O99", description="灰色外套"))
    old.outfit_id = "O99"
    store.write_as_author(BIBLE, bible)
    store.write_as_author("n5/E01", doc)
    chosen = values.characters[0]
    chosen.expression, chosen.pose_position = "紧张", "画面左侧"
    values.characters.append(
        ShotCharacterValues(character_id="C00", expression="不会使用", pose_position="不会使用")
    )
    assert apply_review2("edit", store, target.shot_id, values) == []
    saved = saved_shot(store, target.shot_id)
    assert saved.characters[0].model_dump() == {
        "character_id": old.character_id,
        "outfit_id": "O99",
        "expression": "紧张",
        "pose_position": "画面左侧",
    }
    assert saved.characters[-1].model_dump() == {
        "character_id": "C00",
        "outfit_id": None,
        "expression": "自然",
        "pose_position": "画面内",
    }
    values.characters[-1].expression = "好奇"
    values.characters[-1].pose_position = "门口"
    assert apply_review2("edit", store, target.shot_id, values) == []
    assert saved_shot(store, target.shot_id).characters[-1].expression == "好奇"
    # 移除角色只影响目标镜头，设定库不被适配器改动。
    before = store.read_text(BIBLE)
    values.characters = values.characters[:1]
    assert apply_review2("edit", store, target.shot_id, values) == []
    assert store.read_text(BIBLE) == before
    assert saved_shot(store, target.shot_id).characters == saved.characters[:-1]


@pytest.mark.parametrize("texts", [[], ["改了"], ["改了", "又改了", "额外台词不会新增"]])
def test_dialogue_zip_preserves_count_and_read_only_metadata(board_edit, apply_review2, texts):
    store, doc, target, values = board_edit
    from novel2storyboard.schema import Dialogue

    target.dialogues = [
        Dialogue(type="narration", text="第一句", emotion="平静"),
        Dialogue(type="narration", text="第二句"),
    ]
    store.write_as_author("n5/E01", doc)
    values.dialogues = texts
    assert apply_review2("edit", store, target.shot_id, values) == []
    saved = saved_shot(store, target.shot_id)
    assert len(saved.dialogues) == 2
    assert [d.text for d in saved.dialogues] == (
        ["第一句", "第二句"] if not texts else ["改了", "第二句" if len(texts) == 1 else "又改了"]
    )
    assert [d.model_dump(exclude={"text"}) for d in saved.dialogues] == [
        d.model_dump(exclude={"text"}) for d in target.dialogues
    ]
    assert saved.line_ids == target.line_ids


@pytest.mark.parametrize(
    "bad",
    [
        "empty_summary",
        "short_duration",
        "duplicate_character",
        "unknown_character",
        "long_duration",
    ],
)
def test_format_and_normal_cross_object_failures_write_nothing(
    board_edit, apply_review2, storage_bytes, bad
):
    store, _, target, values = board_edit
    if bad == "empty_summary":
        values.summary = ""
    elif bad == "short_duration":
        values.duration_sec = 0
    elif bad == "duplicate_character":
        values.characters.append(values.characters[0].model_copy())
    elif bad == "unknown_character":
        values.characters.append(
            ShotCharacterValues(character_id="C99", expression="自然", pose_position="画面内")
        )
    else:
        values.duration_sec = 99
    before = storage_bytes(store.root)
    issues = apply_review2("edit", store, target.shot_id, values)
    assert issues
    assert storage_bytes(store.root) == before


def test_degraded_shot_can_save_cross_object_issues(board_edit, apply_review2):
    store, doc, target, values = board_edit
    target.status = ShotStatus.NEEDS_HUMAN
    store.write_as_author("n5/E01", doc)
    values.duration_sec = 99
    assert apply_review2("edit", store, target.shot_id, values) == []
    saved = saved_shot(store, target.shot_id)
    assert saved.status == "needs_human"
    assert any("超过单镜头上限" in message for message in saved.issues)
    assert store.state("n5/E01").degraded


@pytest.mark.parametrize("legacy", [False, True], ids=["当前作品", "旧作品"])
def test_save_recomputes_warnings_and_preserves_only_legacy_remainder(
    board_edit, apply_review2, legacy
):
    store, doc, target, values = board_edit
    if legacy:
        target.line_ids = None
    store.write(
        "n5/E01",
        doc,
        input_fingerprint=store.state("n5/E01").input_fingerprint,
        status=Status.AWAITING_REVIEW,
        warnings=["旧提示"],
    )
    assert apply_review2("edit", store, target.shot_id, values) == []
    warnings = store.state("n5/E01").warnings
    assert any("个镜头" in warning for warning in warnings)
    assert ("旧提示" in warnings) is legacy
