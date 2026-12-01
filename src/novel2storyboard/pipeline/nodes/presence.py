"""剧本和分镜里“谁在说、谁出镜”的提示（ADR-023、ADR-024）。只提示、不退回重试。

1. 有名角色不在对应情节点的人物里（ADR-023）：分镜曾把原文里的“闲人”“酒客”标成王胡、小D
   （devlog #61）。章节理解认对了，是下游借了有名角色的卡。提示作者改用路人卡。
2. 叙述者的话被安到角色头上（ADR-024）：章节理解把作者的议论写成没有人物的情节点，剧本却让
   角色开口；或者角色的内心独白用自己的名字称呼自己（“可阿Q姓什么？”）。提示作者改为旁白。
只提示、不退回：情节点的人物列表偶尔漏人（校准时见过“地保在场没列”），内心独白里也可能是
别人对自己的称呼，退回会误伤；为一句台词让整集重试到降级，代价也不成比例（同 ADR-021）。

剧本和分镜共用这里的判断。只用到对象的字段，不在运行时导入剧本、分镜模块，免得互相导入。
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from novel2storyboard.schema import Character, CharacterRole, StoryBible

if TYPE_CHECKING:
    from novel2storyboard.pipeline.nodes.n1_understand import PlotPoint


def _absent(card: Character | None, points: list["PlotPoint"]) -> bool:
    if card is None or card.role == CharacterRole.EXTRA:
        return False  # 编号不存在由别的检查负责；路人卡本来就不在人物列表里
    present = {name for point in points for name in point.characters}
    return not ({card.name, *card.aliases} & present)


def _absent_message(where: str, what: str, card: Character, points: list["PlotPoint"]) -> str:
    if not any(p.characters for p in points):
        # 情节点一个人物都没列，几乎都是叙述者的议论（《阿Q正传》里 5 个全是“作者……”）
        summaries = "；".join(f"{p.plot_point_id}：{p.summary.rstrip('。')}" for p in points)
        fix = "剧本里应改为旁白（narration），说话人留空"
        if what == "出镜的":
            fix = "这个镜头对应的剧本行应改为旁白，请先回到剧本修改"
        return (
            f"{where}：“{card.name}”出现在没有列出人物的情节点里（{summaries}）。"
            f"这段可能是叙述者的议论：如果是，{fix}"
        )
    listed = "；".join(
        f"{p.plot_point_id}：{'、'.join(p.characters) or '没有列出人物'}" for p in points
    )
    return (
        f"{where}：{what}“{card.name}”不在对应情节点的人物里（{listed}）。"
        "如果这里其实是没有名字的人，应改用路人卡（C00），否则出图时会画成这个角色"
    )


def _self_name(line: Any, card: Character | None) -> str | None:
    """内心独白里用自己的名字称呼自己，返回用到的名字。对白里自报姓名很常见，不查。"""
    if line.type != "inner" or card is None or card.role == CharacterRole.EXTRA:
        return None
    return next((n for n in (card.name, *card.aliases) if n in line.text), None)


def script_presence_warnings(
    reply: Any, plot_points: Mapping[str, "PlotPoint"], bible: StoryBible
) -> list[str]:
    """剧本：说话人不在这一行对应情节点的人物里；内心独白用名字称呼自己。每行最多一条。"""
    cards = {c.character_id: c for c in bible.characters}
    warnings: list[str] = []
    for s, scene in enumerate(reply.scenes, start=1):
        for n, line in enumerate(scene.lines, start=1):
            where = f"第 {s} 场第 {n} 行"
            point = plot_points.get(line.plot_point_id)
            card = cards.get(line.speaker_id) if line.speaker_id else None
            if point is not None and _absent(card, [point]):
                warnings.append(_absent_message(where, "说话人", card, [point]))
            elif name := _self_name(line, card):
                warnings.append(
                    f"{where}：{card.name}的内心独白里用“{name}”称呼自己。这句可能是叙述者的话："
                    "如果是，应改为旁白（narration），说话人留空"
                )
    return warnings


@dataclass(frozen=True)
class ShotPresence:
    """一条镜头级的出镜提示，带镜头位置（第几场第几个，从 1 数）。

    界面按位置把提示挂到镜头卡上；位置是结构化字段，不用从中文提示文字里解析。
    """

    scene_no: int
    shot_no: int
    message: str


def shot_presence_results(reply: Any, ctx: Any) -> list[ShotPresence]:
    """分镜草稿或保存的分镜（只用 scenes[].shots[] 的 line_ids 和 characters）：出镜的有名角色不在这个镜头引用的剧本行所属情节点的人物里。"""
    cards = {c.character_id: c for c in ctx.bible.characters}
    lines = {line.line_id: line for line in ctx.script.all_lines()}
    plot_points: Mapping[str, PlotPoint] = ctx.plot_points
    results: list[ShotPresence] = []
    for s, scene in enumerate(reply.scenes, start=1):
        for k, shot in enumerate(scene.shots, start=1):
            if shot.line_ids is None:
                continue  # 旧分镜没有记录对应的剧本行，没有依据就不提示（ADR-028）
            ids = dict.fromkeys(lines[i].plot_point_id for i in shot.line_ids if i in lines)
            points = [plot_points[i] for i in ids if i in plot_points]
            if not points:
                continue
            for member in shot.characters:
                card = cards.get(member.character_id)
                if _absent(card, points):
                    where = f"第 {s} 场第 {k} 个镜头"
                    results.append(
                        ShotPresence(s, k, _absent_message(where, "出镜的", card, points))
                    )
    return results


def shot_presence_warnings(reply: Any, ctx: Any) -> list[str]:
    """同 shot_presence_results，只要提示文字：生成时存进 state 的就是这些。"""
    return [r.message for r in shot_presence_results(reply, ctx)]
