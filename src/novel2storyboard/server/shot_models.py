"""镜头和剧本的只读传输模型，不复用会输出 snake_case 的内部嵌套模型。"""

from typing import Annotated, Literal

from pydantic import AfterValidator, Field

from novel2storyboard.pipeline.nodes.n4_script import LineType
from novel2storyboard.schema import CROWD_CHARACTER_ID
from novel2storyboard.schema.enums import (
    Beat,
    CameraAngle,
    CameraMovement,
    DialogueType,
    ShotSize,
    ShotStatus,
    TimeOfDay,
)
from novel2storyboard.server.dto import DTO


class SourceRef(DTO):
    chapter: int
    paragraphs: tuple[int, int]


class ShotCharacter(DTO):
    character_id: str
    outfit_id: str | None
    expression: str
    pose_position: str


class Dialogue(DTO):
    type: DialogueType
    speaker_id: str | None
    text: str
    emotion: str | None


class Shot(DTO):
    shot_id: str
    order: int
    source_ref: SourceRef
    line_ids: list[str] | None
    beat: Beat
    summary: str
    shot_size: ShotSize
    camera_angle: CameraAngle
    characters: list[ShotCharacter]
    keyframe: str
    camera_movement: CameraMovement
    action: str
    dialogues: list[Dialogue]
    duration_sec: float
    status: ShotStatus
    issues: list[str]
    edited_by_human: bool


class ScriptLine(DTO):
    line_id: str
    type: LineType
    speaker_id: str | None
    text: str
    emotion: str | None
    plot_point_id: str


class ScriptScene(DTO):
    scene_id: str
    location_id: str
    time_of_day: TimeOfDay
    weather_lighting: str | None
    summary: str
    lines: list[ScriptLine]


class Script(DTO):
    format_version: Literal["0.1"]
    episode_id: str
    scenes: list[ScriptScene]
    degraded: bool
    issues: list[str]


class UnavailableSnapshot(DTO):
    available: Literal[False] = False
    message: str


def _require_crowd(names: dict[str, str]) -> dict[str, str]:
    if CROWD_CHARACTER_ID not in names:
        raise ValueError("角色姓名缺少内置路人。")
    return names


CharacterNames = Annotated[dict[str, str], AfterValidator(_require_crowd)]


class AvailableScript(DTO):
    available: Literal[True] = True
    character_names: CharacterNames
    script: Script


ScriptSnapshot = Annotated[AvailableScript | UnavailableSnapshot, Field(discriminator="available")]
