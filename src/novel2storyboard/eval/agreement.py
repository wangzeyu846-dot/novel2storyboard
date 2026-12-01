"""一致程度的计算：两组 1～5 分按“作品、产物、指标”配对，算完全一致和相差不超过 1 分的比例。

从 calibration.py 拆出（保持单文件不超过 300 行），行为不变。人工和评委的配对在
calibration.agreement；这里只放不依赖人工表格的部分，导出表格时的重复检查也用它。
"""

from novel2storyboard.eval.results import ResultRow
from novel2storyboard.schema.common import StrictModel


def node_of(key: str) -> str:
    return key.split("/", 1)[0]


class Agreement(StrictModel):
    n: int
    exact: float
    within_one: float
    # 键是“节点/指标”（n4 和 n5 都有 faithful，不能混在一起）；值是（配对数, exact, within_one）
    by_metric: dict[str, tuple[int, float, float]]


Pair = tuple[str, int, int]  # （节点/指标，甲的分数，乙的分数）


def scores_by_key(
    rows: list[ResultRow], judge_node: str | None = None
) -> dict[tuple[str, str, str], int]:
    """（作品、产物、指标）→ 分数；同一键出现多行就报错，不能静默覆盖后算出错位的配对。"""
    scores: dict[tuple[str, str, str], int] = {}
    repeated = 0
    for row in rows:
        if row.status != "ok" or (judge_node is not None and row.judge_node != judge_node):
            continue
        for metric, score in row.scores.items():
            repeated += (row.novel, row.key, metric) in scores
            scores[(row.novel, row.key, metric)] = score
    if repeated:
        raise ValueError(
            f"同一作品、产物、指标有 {repeated} 组重复，请先按 variant 和 repeat 分开再比较"
        )
    return scores


def stats(pairs: list[Pair]) -> Agreement:
    def rate(items: list[Pair], gap: int) -> float:
        return sum(abs(a - b) <= gap for _, a, b in items) / len(items) if items else 0.0

    metrics = sorted({m for m, _, _ in pairs})
    by_metric = {}
    for metric in metrics:
        items = [p for p in pairs if p[0] == metric]
        by_metric[metric] = (len(items), rate(items, 0), rate(items, 1))
    return Agreement(
        n=len(pairs), exact=rate(pairs, 0), within_one=rate(pairs, 1), by_metric=by_metric
    )


def compare_runs(a: list[ResultRow], b: list[ResultRow]) -> Agreement:
    """两组评分按“作品、产物、指标”配对，只比较两边都有的；任一边有重复键就报错。"""
    first, second = scores_by_key(a), scores_by_key(b)
    pairs = [
        (f"{node_of(key)}/{metric}", first[(novel, key, metric)], second[(novel, key, metric)])
        for novel, key, metric in sorted(first.keys() & second.keys())
    ]
    return stats(pairs)
