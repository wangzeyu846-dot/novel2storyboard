"""剧集 → 场次 → 镜头（设计文档 4.3～4.7）。

这里只放“单个对象内部就能判断”的规则。需要和角色卡、原文比对的规则在 validate.py。
"""

from typing import Annotated, Literal, Self

from pydantic import Field, StringConstraints, model_validator

from novel2storyboard.schema.common import NonEmptyStr, StrictModel, find_duplicates
from novel2storyboard.schema.enums import (
    Beat,
    CameraAngle,
    CameraMovement,
    DialogueType,
    ShotSize,
    ShotStatus,
    TimeOfDay,
)

# 一句话内容不超过 30 字，本集梗概不超过 100 字：太长说明没有概括
ShotSummary = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=30)]
# 梗概是给作者看的，不是下游的硬性输入：建议 100 字以内（Prompt 照此要求），
# 超出建议只在分集计划检查里提示；超过 150 字才算不合格（ADR-021）。
# 原来硬卡 100 字时，网文分集计划三轮都因个别梗概多出几个字而整份降级（devlog #45）。
SYNOPSIS_SUGGESTED_CHARS = 100
Synopsis = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=150)]


class SourceRef(StrictModel):
    """原文出处：第几章的第几段到第几段（段落编号由程序预处理时打上）。"""

    chapter: int = Field(ge=1)
    paragraphs: tuple[int, int]

    @model_validator(mode="after")
    def _range_ordered(self) -> Self:
        start, end = self.paragraphs
        if start < 1:
            raise ValueError(f"段落编号从 1 开始，当前起始段为 {start}")
        if start > end:
            raise ValueError(f"起始段 {start} 不能大于结束段 {end}")
        return self


class ShotCharacter(StrictModel):
    """镜头中的一个角色：只写这一镜会变的部分，外观由角色卡保证。"""

    character_id: NonEmptyStr
    outfit_id: NonEmptyStr | None = None
    expression: NonEmptyStr
    pose_position: NonEmptyStr


class Dialogue(StrictModel):
    """一句台词。"""

    type: DialogueType
    speaker_id: NonEmptyStr | None = None
    text: NonEmptyStr
    emotion: NonEmptyStr | None = None

    @model_validator(mode="after")
    def _check_speaker_and_text(self) -> Self:
        if self.type == DialogueType.NARRATION:
            if self.speaker_id is not None:
                raise ValueError("旁白不属于任何角色，speaker_id 必须填 null，或者删除这个字段")
        elif self.speaker_id is None:
            raise ValueError(f"类型为 {self.type.value} 的台词必须填写 speaker_id")
        if not any(ch.isalnum() for ch in self.text):
            raise ValueError("台词内容不能只有标点或空格")
        return self


class Shot(StrictModel):
    """一个镜头。"""

    # 定位
    shot_id: NonEmptyStr
    order: int = Field(ge=1)
    source_ref: SourceRef
    # 对应的剧本行编号；旧文件没有。有了它才能从镜头追溯到情节点，并在作者改完后重查出镜提示（ADR-028）
    line_ids: list[NonEmptyStr] | None = None
    # 叙事
    beat: Beat
    summary: ShotSummary
    # 画面（给出图）
    shot_size: ShotSize
    camera_angle: CameraAngle
    characters: list[ShotCharacter]
    keyframe: NonEmptyStr
    # 运动（给视频）
    camera_movement: CameraMovement
    action: NonEmptyStr
    # 声音
    dialogues: list[Dialogue] = Field(default_factory=list)
    # 时长
    # 下限 1 秒：更短的镜头下游无法生成。禁止无穷大：存盘后会变成 null，文件读不回
    duration_sec: float = Field(ge=1, allow_inf_nan=False)
    # 流程
    status: ShotStatus
    issues: list[str] = Field(default_factory=list)
    edited_by_human: bool

    @model_validator(mode="after")
    def _characters_unique(self) -> Self:
        duplicates = find_duplicates(c.character_id for c in self.characters)
        if duplicates:
            raise ValueError(f"同一个镜头里角色重复出现：{'、'.join(duplicates)}")
        return self


class Scene(StrictModel):
    """一场戏：同一地点、同一时间的一段连续戏，地点和时间只写一次。"""

    scene_id: NonEmptyStr
    order: int = Field(ge=1)
    location_id: NonEmptyStr
    time_of_day: TimeOfDay
    weather_lighting: NonEmptyStr | None = None
    summary: NonEmptyStr
    shots: list[Shot] = Field(min_length=1)


class Episode(StrictModel):
    """一集。"""

    episode_id: NonEmptyStr
    title: NonEmptyStr
    source_chapters: list[Annotated[int, Field(ge=1)]] = Field(min_length=1)
    synopsis: Synopsis
    scenes: list[Scene] = Field(min_length=1)


class EpisodeDocument(StrictModel):
    """一个剧集的分镜文件（顶层）。"""

    schema_version: Literal["0.1"]
    episode: Episode
