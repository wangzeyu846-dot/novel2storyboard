"""作者拿到结果后要改多少：设计文档第 7 节的“每集平均要改几处”。

口径（用户决定，2026-11-18）：
- 只统计最终交付的分镜（n5）：最贴近“作者拿到结果要改多少”；
- 打分表格按“产物 × 指标”逐行标注，同一集会有好几行。作者在这几行的“改几处”都填这一集
  总共要改几处，程序取最大值：只填了一行也不会漏，填了多行也不会重复计数；
- “要改吗”填“否”且没填数，算 0 处；两列都没填的集不计入。

有效性：只统计能对上所选结果里真实 n5 结果行（同作品、同产物键）的标注，作品名、集号写错
的标注列出来并排除；“改几处”写坏了（解析失败）的那一集整集不计入，不能当成 0 处。
按作品分别汇总：真人难例和 AI 网文混在一起平均没有意义。
"""

from novel2storyboard.eval.agreement import node_of
from novel2storyboard.eval.calibration import HumanLabel
from novel2storyboard.eval.results import ResultRow
from novel2storyboard.schema.common import StrictModel

STORYBOARD_NODE = "n5"


class Revisions(StrictModel):
    novel: str = "（未分作品）"  # 旧的一致程度文件不分作品
    episodes: int  # 有回答的集数
    total: int  # 合计要改几处
    mean: float  # 每集平均要改几处


def revision_summary(
    labels: list[HumanLabel], rows: list[ResultRow]
) -> tuple[list[Revisions], list[str]]:
    """按作品汇总。rows 是所选 --from、--variant 的结果行。返回（各作品的汇总，中文问题）。"""
    real = {(r.novel, r.key) for r in rows if node_of(r.key) == STORYBOARD_NODE}
    per_episode: dict[tuple[str, str], int] = {}
    broken: dict[tuple[str, str], int] = {}  # 写坏的集 → 表格行号
    problems: list[str] = []
    for label in labels:
        answered = label.revise is not None or label.revise_count is not None
        if node_of(label.key) != STORYBOARD_NODE or not (answered or label.count_invalid):
            continue
        episode = (label.novel, label.key)
        if episode not in real:
            problems.append(
                f"第 {label.row_no} 行：所选结果里没有「{label.novel}」的 {label.key}，"
                "这一行的“要改几处”不计入"
            )
        elif label.count_invalid:
            broken.setdefault(episode, label.row_no)
        elif label.revise_count is not None or label.revise is False:
            count = label.revise_count or 0
            per_episode[episode] = max(per_episode.get(episode, 0), count)
    for (novel, key), row_no in broken.items():
        per_episode.pop((novel, key), None)
        problems.append(
            f"第 {row_no} 行：「{novel}」的 {key} 的“改几处”没写对，这一集不计入“要改几处”"
            "（评分照常统计）"
        )
    return _by_novel(per_episode), problems


def _by_novel(per_episode: dict[tuple[str, str], int]) -> list[Revisions]:
    found = []
    for novel in sorted({novel for novel, _ in per_episode}):
        counts = [count for (n, _), count in per_episode.items() if n == novel]
        total = sum(counts)
        found.append(
            Revisions(novel=novel, episodes=len(counts), total=total, mean=total / len(counts))
        )
    return found
