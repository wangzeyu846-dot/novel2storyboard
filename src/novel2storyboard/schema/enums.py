"""分镜格式中的所有固定选项，以及它们在界面上显示的中文标签。

选项值用英文代码（见设计文档第 8 节）：英文代码稳定，不会出现“特写”“大特写”
“close-up”这类同义词混用；界面通过 zh_label 显示中文。
"""

from enum import StrEnum


class ShotSize(StrEnum):
    """景别"""

    EXTREME_LONG = "extreme_long"
    LONG = "long"
    MEDIUM = "medium"
    CLOSE = "close"
    CLOSE_UP = "close_up"


class CameraAngle(StrEnum):
    """机位角度"""

    EYE_LEVEL = "eye_level"
    HIGH = "high"
    LOW = "low"
    OVER_SHOULDER = "over_shoulder"
    POV = "pov"


class CameraMovement(StrEnum):
    """运镜"""

    STATIC = "static"
    PUSH_IN = "push_in"
    PULL_OUT = "pull_out"
    PAN = "pan"
    TRACK = "track"
    FOLLOW = "follow"
    CRANE = "crane"


class Beat(StrEnum):
    """叙事作用"""

    SETUP = "setup"
    BUILDUP = "buildup"
    CONFLICT = "conflict"
    TWIST = "twist"
    EMOTION = "emotion"
    TRANSITION = "transition"


class TimeOfDay(StrEnum):
    """时间段"""

    DAWN = "dawn"
    DAY = "day"
    DUSK = "dusk"
    NIGHT = "night"


class DialogueType(StrEnum):
    """台词类型"""

    DIALOGUE = "dialogue"
    INNER = "inner"
    NARRATION = "narration"
    OFF_SCREEN = "off_screen"


class ShotStatus(StrEnum):
    """镜头状态"""

    DRAFT = "draft"
    APPROVED = "approved"
    NEEDS_HUMAN = "needs_human"


class CharacterRole(StrEnum):
    """角色定位"""

    PROTAGONIST = "protagonist"
    SUPPORTING = "supporting"
    MINOR = "minor"
    # 无名的人（闲人、酒客、看客）：只有程序内置的路人卡用这一类，不套固定长相（ADR-023）
    EXTRA = "extra"


class AspectRatio(StrEnum):
    """画幅比例"""

    PORTRAIT = "9:16"
    LANDSCAPE = "16:9"


# 按选项类分组：不同类里即使出现相同的英文代码，中文标签也不会互相覆盖。
_ZH_LABELS: dict[type[StrEnum], dict[str, str]] = {
    ShotSize: {
        ShotSize.EXTREME_LONG: "远景",
        ShotSize.LONG: "全景",
        ShotSize.MEDIUM: "中景",
        ShotSize.CLOSE: "近景",
        ShotSize.CLOSE_UP: "特写",
    },
    CameraAngle: {
        CameraAngle.EYE_LEVEL: "平视",
        CameraAngle.HIGH: "俯拍",
        CameraAngle.LOW: "仰拍",
        CameraAngle.OVER_SHOULDER: "过肩",
        CameraAngle.POV: "主观视角",
    },
    CameraMovement: {
        CameraMovement.STATIC: "固定",
        CameraMovement.PUSH_IN: "推",
        CameraMovement.PULL_OUT: "拉",
        CameraMovement.PAN: "摇",
        CameraMovement.TRACK: "移",
        CameraMovement.FOLLOW: "跟",
        CameraMovement.CRANE: "升降",
    },
    Beat: {
        Beat.SETUP: "交代",
        Beat.BUILDUP: "铺垫",
        Beat.CONFLICT: "冲突",
        Beat.TWIST: "反转",
        Beat.EMOTION: "情绪",
        Beat.TRANSITION: "过渡",
    },
    TimeOfDay: {
        TimeOfDay.DAWN: "清晨",
        TimeOfDay.DAY: "白天",
        TimeOfDay.DUSK: "黄昏",
        TimeOfDay.NIGHT: "夜晚",
    },
    DialogueType: {
        DialogueType.DIALOGUE: "对白",
        DialogueType.INNER: "内心独白",
        DialogueType.NARRATION: "旁白",
        DialogueType.OFF_SCREEN: "画外音",
    },
    ShotStatus: {
        ShotStatus.DRAFT: "草稿",
        ShotStatus.APPROVED: "已审核",
        ShotStatus.NEEDS_HUMAN: "需人工处理",
    },
    CharacterRole: {
        CharacterRole.PROTAGONIST: "主角",
        CharacterRole.SUPPORTING: "配角",
        CharacterRole.MINOR: "龙套",
        CharacterRole.EXTRA: "群众",
    },
    AspectRatio: {
        AspectRatio.PORTRAIT: "竖屏",
        AspectRatio.LANDSCAPE: "横屏",
    },
}


def zh_label(value: StrEnum) -> str:
    """返回某个选项在界面上显示的中文标签。"""
    return _ZH_LABELS[type(value)][value]
