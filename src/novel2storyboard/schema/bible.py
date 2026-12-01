"""整部作品共用的设定：项目设置、角色卡、场景卡（设计文档 4.0～4.2）。

角色外观只在角色卡里写一次，镜头里只引用编号，从源头保证跨镜头一致。
"""

from typing import Literal, Self

from pydantic import Field, model_validator

from novel2storyboard.schema.common import NonEmptyStr, StrictModel, find_duplicates
from novel2storyboard.schema.enums import AspectRatio, CharacterRole


class ProjectSettings(StrictModel):
    """项目级设置，整部作品统一。"""

    aspect_ratio: AspectRatio = AspectRatio.PORTRAIT
    # 禁止无穷大：那等于没有上限，而且存盘后会变成 null
    max_shot_duration_sec: float = Field(default=8, gt=0, allow_inf_nan=False)


class Outfit(StrictModel):
    """角色的服饰变体，比如婚礼礼服、受伤后的衣服。"""

    outfit_id: NonEmptyStr
    description: NonEmptyStr


class Character(StrictModel):
    """角色卡。"""

    character_id: NonEmptyStr
    name: NonEmptyStr
    aliases: list[NonEmptyStr] = Field(default_factory=list)
    role: CharacterRole
    appearance: NonEmptyStr
    default_outfit: NonEmptyStr
    outfits: list[Outfit] = Field(default_factory=list)
    personality: NonEmptyStr | None = None
    reference_images: list[NonEmptyStr] = Field(default_factory=list)

    @model_validator(mode="after")
    def _outfit_ids_unique(self) -> Self:
        duplicates = find_duplicates(o.outfit_id for o in self.outfits)
        if duplicates:
            raise ValueError(f"服饰编号重复：{'、'.join(duplicates)}")
        return self


# 内置路人卡（ADR-023）：剧本和分镜里没有名字的人（闲人、酒客、看客）都用它，不借有名角色的卡，
# 否则出图时会被画成那个人。它没有固定长相，下游出图按镜头画面的描述画，不做跨镜头一致性。
# 编号 C00 留给它，模型生成的角色卡从 C01 开始，不会撞号。
CROWD_CHARACTER_ID = "C00"


def crowd_character() -> Character:
    return Character(
        character_id=CROWD_CHARACTER_ID,
        name="路人",
        aliases=["群众", "无名的人"],
        role=CharacterRole.EXTRA,
        appearance="无固定外貌：按镜头画面里的描述绘制，不做跨镜头一致性",
        default_outfit="按镜头画面里的描述",
    )


class Location(StrictModel):
    """场景卡：只写不随时间变化的特征，时间和天气写在场次里。"""

    location_id: NonEmptyStr
    name: NonEmptyStr
    description: NonEmptyStr
    reference_images: list[NonEmptyStr] = Field(default_factory=list)


class StoryBible(StrictModel):
    """故事设定库：项目设置 + 全部角色卡 + 全部场景卡。单独存成一个文件，所有剧集共用。"""

    schema_version: Literal["0.1"]
    settings: ProjectSettings = Field(default_factory=ProjectSettings)
    characters: list[Character]
    locations: list[Location]

    @model_validator(mode="after")
    def _ids_unique(self) -> Self:
        duplicates = find_duplicates(c.character_id for c in self.characters)
        if duplicates:
            raise ValueError(f"角色编号重复：{'、'.join(duplicates)}")
        duplicates = find_duplicates(loc.location_id for loc in self.locations)
        if duplicates:
            raise ValueError(f"场景编号重复：{'、'.join(duplicates)}")
        return self
