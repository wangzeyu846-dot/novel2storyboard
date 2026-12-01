"""单镜头传输合同；复用核心字段类型，把引用及业务校验留给保存逻辑。"""

from pydantic import Field

from novel2storyboard.schema.common import NonEmptyStr
from novel2storyboard.schema.enums import Beat, CameraAngle, CameraMovement, ShotSize
from novel2storyboard.schema.episode import ShotSummary
from novel2storyboard.server.dto import DTO


class ShotCharacterValues(DTO):
    character_id: NonEmptyStr
    expression: NonEmptyStr
    pose_position: NonEmptyStr


class ShotEditValues(DTO):
    summary: ShotSummary
    shot_size: ShotSize
    camera_angle: CameraAngle
    camera_movement: CameraMovement
    beat: Beat
    keyframe: NonEmptyStr
    action: NonEmptyStr
    # 页面合同要求 JSON 数值，不能把布尔值或数字字符串当作作者输入的时长。
    duration_sec: float = Field(ge=1, allow_inf_nan=False, strict=True)
    characters: list[ShotCharacterValues]
    dialogues: list[NonEmptyStr]
