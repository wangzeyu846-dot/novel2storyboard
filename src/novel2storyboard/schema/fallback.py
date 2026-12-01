"""降级保底镜头（设计文档 5.4）。

模型多次输出不合格时，用它生成一个“占位”镜头：流程不中断，但明确标记为需人工处理，
并附上失败原因和原文片段，作者不用回去翻小说就能直接改写。绝不悄悄补成看似正常的数据。
"""

import math

from novel2storyboard.schema.duration import estimate_speech_seconds
from novel2storyboard.schema.enums import Beat, CameraAngle, CameraMovement, ShotSize, ShotStatus
from novel2storyboard.schema.episode import Dialogue, Shot, ShotCharacter, SourceRef

PLACEHOLDER = "【待人工补充】"
FALLBACK_NO_DIALOGUE_SEC = 3


def make_fallback_shot(
    *,
    shot_id: str,
    order: int,
    source_ref: SourceRef,
    source_excerpt: str,
    reasons: list[str],
    characters: list[ShotCharacter] | None = None,
    dialogues: list[Dialogue] | None = None,
    line_ids: list[str] | None = None,
) -> Shot:
    """生成保底镜头。能确定的信息（编号、出处、角色、台词）保留，其余填保底值。

    调用方要保证传入的 shot_id、order、source_ref 以及保留下来的角色、台词本身是合格的，
    否则这里会抛出校验异常。注意：台词很长时，按字数估算出的时长可能超过单镜头上限，
    这个保底镜头再做跨对象校验时仍会报“时长超限”，要由人工拆分。
    """
    dialogues = dialogues or []
    if dialogues:
        duration = max(1, math.ceil(estimate_speech_seconds(dialogues)))
    else:
        duration = FALLBACK_NO_DIALOGUE_SEC
    return Shot(
        shot_id=shot_id,
        order=order,
        source_ref=source_ref,
        line_ids=line_ids,
        beat=Beat.SETUP,
        summary=PLACEHOLDER,
        shot_size=ShotSize.MEDIUM,
        camera_angle=CameraAngle.EYE_LEVEL,
        characters=characters or [],
        keyframe=PLACEHOLDER,
        camera_movement=CameraMovement.STATIC,
        action=PLACEHOLDER,
        dialogues=dialogues,
        duration_sec=duration,
        status=ShotStatus.NEEDS_HUMAN,
        issues=[*reasons, f"原文：{source_excerpt}"],
        edited_by_human=False,
    )
