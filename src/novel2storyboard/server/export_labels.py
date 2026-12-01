"""导出展示标签仅映射现有数据，不改作者正文或创造场景信息。"""

import re

from novel2storyboard.schema import Dialogue, ShotCharacter
from novel2storyboard.schema.enums import DialogueType, zh_label
from novel2storyboard.server.snapshot_checks import diagnostic
from novel2storyboard.server.views.episode import EpisodeView, ShotCard


def episode_label(episode_id: str) -> str:
    return f"第 {int(episode_id[1:])} 集"


def summary_label(count: int, seconds: float) -> str:
    return f"{count} 镜 · {str(seconds).removesuffix('.0')} 秒"


def character_label(character: ShotCharacter, names: dict[str, str]) -> str:
    return f"{names.get(character.character_id, '未知角色')}（{character.expression}；{character.pose_position}）"


def dialogue_label(dialogue: Dialogue, names: dict[str, str]) -> str:
    kind = zh_label(dialogue.type)
    speaker = (
        ""
        if dialogue.type == DialogueType.NARRATION
        else names.get(dialogue.speaker_id, "未知角色")
    )
    label = f"{speaker} · {kind}" if speaker else kind
    if dialogue.emotion:
        label += f"（{dialogue.emotion}）"
    return f"{label}：{dialogue.text}"


def markers(card: ShotCard) -> list[str]:
    return [
        label
        for condition, label in (
            (card.needs_human, "需人工处理（保底）"),
            (bool(card.placeholders), "待补全"),
            (card.edited, "已人工修改"),
        )
        if condition
    ]


def display_warnings(view: EpisodeView, messages: list[str]) -> list[str]:
    """只用于历史诊断；现场含作者引文的提示不经过这里。"""
    labels = {
        card.shot.shot_id: f"第 {card.scene_no} 场 · 镜 {card.shot.order:02d}"
        for card in view.shots
    }
    labels.update(view.character_names)
    internal = re.compile(
        r"(?<![A-Za-z0-9_-])(?:n[1-6]/[A-Za-z0-9_./-]+|[ECLP][0-9]+(?:-[A-Za-z0-9]+)*)(?![A-Za-z0-9_-])"
    )
    output = []
    for message in messages:
        message = diagnostic(message)
        # 一次替换，不再次扫描替换后的作者姓名，避免把姓名里的字母数字当编号。
        tokens = [match[0] for match in internal.finditer(message)]
        if any(token not in labels and not re.fullmatch(r"E[0-9]+", token) for token in tokens):
            message = "历史提示含无法映射的内部编号，请在镜书中核对。"
        else:
            message = internal.sub(
                lambda m: labels[m[0]] if m[0] in labels else episode_label(m[0]), message
            )
        output.append(message)
    return list(dict.fromkeys(output))
