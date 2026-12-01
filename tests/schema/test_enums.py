import pytest

from novel2storyboard.schema.enums import (
    AspectRatio,
    Beat,
    CameraAngle,
    CameraMovement,
    CharacterRole,
    DialogueType,
    ShotSize,
    ShotStatus,
    TimeOfDay,
    zh_label,
)

ALL_ENUMS = [
    ShotSize,
    CameraAngle,
    CameraMovement,
    Beat,
    TimeOfDay,
    DialogueType,
    ShotStatus,
    CharacterRole,
    AspectRatio,
]


def test_codes_match_spec():
    assert [e.value for e in ShotSize] == ["extreme_long", "long", "medium", "close", "close_up"]
    assert [e.value for e in CameraAngle] == ["eye_level", "high", "low", "over_shoulder", "pov"]
    assert [e.value for e in CameraMovement] == [
        "static",
        "push_in",
        "pull_out",
        "pan",
        "track",
        "follow",
        "crane",
    ]
    assert [e.value for e in Beat] == [
        "setup",
        "buildup",
        "conflict",
        "twist",
        "emotion",
        "transition",
    ]
    assert [e.value for e in TimeOfDay] == ["dawn", "day", "dusk", "night"]
    assert [e.value for e in DialogueType] == ["dialogue", "inner", "narration", "off_screen"]
    assert [e.value for e in ShotStatus] == ["draft", "approved", "needs_human"]
    assert [e.value for e in CharacterRole] == ["protagonist", "supporting", "minor", "extra"]
    assert [e.value for e in AspectRatio] == ["9:16", "16:9"]


def test_every_member_has_zh_label():
    for enum_cls in ALL_ENUMS:
        for member in enum_cls:
            assert zh_label(member)  # 不为空


def test_zh_label_values():
    assert zh_label(ShotSize.CLOSE_UP) == "特写"
    assert zh_label(DialogueType.OFF_SCREEN) == "画外音"
    assert zh_label(CameraMovement.PUSH_IN) == "推"
    assert zh_label(AspectRatio.PORTRAIT) == "竖屏"


def test_chinese_value_is_not_a_valid_code():
    with pytest.raises(ValueError):
        ShotSize("特写")


# 与设计文档第 4 节逐项对照的完整标签表（按选项定义的顺序）
EXPECTED_LABELS = {
    ShotSize: ["远景", "全景", "中景", "近景", "特写"],
    CameraAngle: ["平视", "俯拍", "仰拍", "过肩", "主观视角"],
    CameraMovement: ["固定", "推", "拉", "摇", "移", "跟", "升降"],
    Beat: ["交代", "铺垫", "冲突", "反转", "情绪", "过渡"],
    TimeOfDay: ["清晨", "白天", "黄昏", "夜晚"],
    DialogueType: ["对白", "内心独白", "旁白", "画外音"],
    ShotStatus: ["草稿", "已审核", "需人工处理"],
    CharacterRole: ["主角", "配角", "龙套", "群众"],
    AspectRatio: ["竖屏", "横屏"],
}


def test_all_zh_labels_match_design_doc():
    assert set(EXPECTED_LABELS) == set(ALL_ENUMS)
    for enum_cls, labels in EXPECTED_LABELS.items():
        assert [zh_label(member) for member in enum_cls] == labels
