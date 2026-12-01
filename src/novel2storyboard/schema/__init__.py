"""结构化分镜格式：上下游之间的“合同”。

设计文档见 docs/specs/2026-11-16-storyboard-schema-design.md。
其他模块统一从这里导入，不直接依赖内部文件。
"""

from novel2storyboard.schema.bible import (
    CROWD_CHARACTER_ID,
    Character,
    Location,
    Outfit,
    ProjectSettings,
    StoryBible,
    crowd_character,
)
from novel2storyboard.schema.common import SCHEMA_VERSION, ValidationIssue
from novel2storyboard.schema.duration import (
    CHARS_PER_SECOND,
    count_speech_chars,
    estimate_speech_seconds,
)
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
from novel2storyboard.schema.episode import (
    Dialogue,
    Episode,
    EpisodeDocument,
    Scene,
    Shot,
    ShotCharacter,
    SourceRef,
)
from novel2storyboard.schema.fallback import (
    FALLBACK_NO_DIALOGUE_SEC,
    PLACEHOLDER,
    make_fallback_shot,
)
from novel2storyboard.schema.feedback import format_issues
from novel2storyboard.schema.ids import make_id, next_seq_id
from novel2storyboard.schema.parse import parse_episode_json, parse_json_as
from novel2storyboard.schema.validate import SourceIndex, validate_episode

__all__ = [
    "CHARS_PER_SECOND",
    "CROWD_CHARACTER_ID",
    "FALLBACK_NO_DIALOGUE_SEC",
    "PLACEHOLDER",
    "SCHEMA_VERSION",
    "AspectRatio",
    "Beat",
    "CameraAngle",
    "CameraMovement",
    "Character",
    "CharacterRole",
    "Dialogue",
    "DialogueType",
    "Episode",
    "EpisodeDocument",
    "Location",
    "Outfit",
    "ProjectSettings",
    "Scene",
    "Shot",
    "ShotCharacter",
    "ShotSize",
    "ShotStatus",
    "SourceIndex",
    "SourceRef",
    "StoryBible",
    "TimeOfDay",
    "ValidationIssue",
    "count_speech_chars",
    "crowd_character",
    "estimate_speech_seconds",
    "format_issues",
    "make_fallback_shot",
    "make_id",
    "next_seq_id",
    "parse_episode_json",
    "parse_json_as",
    "validate_episode",
    "zh_label",
]
