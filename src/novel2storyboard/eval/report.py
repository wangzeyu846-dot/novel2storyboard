"""评测报告的数据表：把 evalruns/ 下所有结果汇总成一份 Markdown，评测报告引用其中的数字。

只做汇总，不调用模型、不花钱。质量指标按（实验、作品、评委、变体）分组：不同作品（真人难例
和 AI 网文）不能混在一起平均；生成过程按（实验、作品、变体、节点）分组，与评委无关。
"""

import json
from collections import defaultdict
from pathlib import Path

from novel2storyboard.eval.agreement import Agreement, node_of
from novel2storyboard.eval.budget import EVAL_BUDGET, call_records
from novel2storyboard.eval.metrics import CallStats
from novel2storyboard.eval.results import RESULTS_FILE, ResultRow, read_rows
from novel2storyboard.eval.revisions import Revisions

HEADER = "<!-- 本文件由 n2s eval report 生成，不要手改 -->"
CALIBRATION_DIR = Path("calibration")
LEGACY_AGREEMENT = "agreement.json"  # 按 variant 分文件之前的旧文件
JUDGE_NODES = ("judge", "judge_cross")
_AGREEMENT_TITLES = {
    "judge_vs_human": "judge 与人工",
    "judge_cross_vs_human": "judge_cross 与人工",
    "judge_vs_judge_cross": "judge 与 judge_cross",
}
_STATUSES = ("ok", "refused", "degraded", "judge_failed")
Group = tuple[str, str, str, str]  # （实验、作品、评委、变体）


def _table(header: list[str], lines: list[list[str]]) -> list[str]:
    out = ["| " + " | ".join(header) + " |", "|" + " --- |" * len(header)]
    return out + ["| " + " | ".join(cells) + " |" for cells in lines] + [""]


def _grouped(evalruns: Path) -> dict[Group, list[ResultRow]]:
    groups: dict[Group, list[ResultRow]] = defaultdict(list)
    for directory in sorted(p for p in evalruns.iterdir() if (p / RESULTS_FILE).is_file()):
        for row in read_rows(directory):
            groups[(row.experiment, row.novel, row.judge_node, row.variant)].append(row)
    return dict(sorted(groups.items()))


def _metric_section(groups: dict[Group, list[ResultRow]]) -> list[str]:
    """先按每次运行（repeat）求平均，再看各次运行的平均值：样本之间的差异不是运行波动。"""
    lines = []
    for group, rows in groups.items():
        per_run: dict[str, dict[int, list[float]]] = defaultdict(lambda: defaultdict(list))
        for row in rows:
            # 指标名加产物节点前缀（n4、n5 都有 faithful），和 Agreement.by_metric 的键一致
            clash = row.metrics.keys() & row.scores.keys()
            if clash:  # 两种指标量纲不同（比例和 1～5 分），重名会被混在一起平均
                raise ValueError(f"{row.key} 的程序指标和评委指标重名：{'、'.join(sorted(clash))}")
            if row.status != "ok":  # 降级、评委失败的行不进质量平均，比例在状态统计里单列
                continue
            for name, value in [*row.metrics.items(), *row.scores.items()]:
                per_run[f"{node_of(row.key)}/{name}"][row.repeat].append(value)
        for name, runs in sorted(per_run.items()):
            means = [sum(found) / len(found) for _, found in sorted(runs.items())]
            samples = sum(len(found) for found in runs.values())
            spread = f"{min(means):.2f}～{max(means):.2f}"
            average = f"{sum(means) / len(means):.2f}"
            lines.append([*group, name, str(len(means)), str(samples), average, spread])
    header = ["实验", "作品", "评委", "变体", "指标", "重复次数", "样本数"]
    header += ["各次运行平均值的平均", "各次运行的范围"]
    note = (
        "质量平均只统计正常产出的样本；降级或失败的比例单列（见状态统计）。"
        "每次运行先求平均，再对各次运行的平均值求平均和范围；只有 1 次运行时，范围就是这一个值，"
        "不代表运行波动。"
    )
    return ["## 各项指标", "", note, "", *_table(header, lines)]


def _status_section(groups: dict[Group, list[ResultRow]]) -> list[str]:
    lines, versions = [], []
    for group, rows in groups.items():
        counts = {s: sum(r.status == s for r in rows) for s in _STATUSES}
        # 被拒绝的重跑没有产物，不算进分母
        produced = len(rows) - counts["refused"]
        rate = f"{counts['degraded'] / produced:.0%}" if produced else "—"
        lines.append([*group, *map(str, counts.values()), rate])
        used = sorted({r.prompt_version for r in rows if r.prompt_version is not None})
        versions.append([*group, "、".join(map(str, used)) or "无"])
    header = ["实验", "作品", "评委", "变体", "正常", "被拒绝", "降级", "评委失败", "降级率"]
    return [
        "## 状态统计",
        "",
        "降级率 = 降级行数 ÷（全部行数 − 被拒绝行数）。",
        "",
        *_table(header, lines),
        "## Prompt 版本",
        "",
        *_table(["实验", "作品", "评委", "变体", "Prompt 版本"], versions),
    ]


def _generation_section(groups: dict[Group, list[ResultRow]]) -> list[str]:
    """一次通过率、重试、降级、tokens、耗时（设计文档 7.2 的通用指标）。

    按生成单元去重：对照组一次调用产出好几个产物，这几行共用同一份调用统计；同一产物被
    两个评委各评一次也是两行。冻结评测集的生成统计来自冻结时保存的摘要，只用于展示，
    不进花费（花费只看 evalruns/ 里的调用记录）。
    """
    units: dict[tuple[str, str, str, str], dict[tuple[int, str], CallStats]] = defaultdict(dict)
    for rows in groups.values():
        for row in rows:
            if row.calls is None:
                continue
            unit = row.generation_unit or row.key  # 旧结果行没有这个字段，一个产物一次生成
            group = (row.experiment, row.novel, row.variant, node_of(unit))
            units[group][(row.repeat, unit)] = row.calls
    lines = []
    for group, found in sorted(units.items()):
        stats = list(found.values())
        n = len(stats)
        first = sum(s.attempts == 1 and not s.exhausted for s in stats) / n
        retries = sum(s.attempts - 1 for s in stats) / n
        exhausted = sum(s.exhausted for s in stats) / n
        tokens_in = sum(s.input_tokens for s in stats) / n
        tokens_out = sum(s.output_tokens for s in stats) / n
        seconds = sum(s.seconds for s in stats) / n
        lines.append(
            [*group, str(n), f"{first:.0%}", f"{retries:.2f}", f"{exhausted:.0%}"]
            + [f"{tokens_in:.0f}", f"{tokens_out:.0f}", f"{seconds:.1f}"]
        )
    header = ["实验", "作品", "变体", "节点", "生成次数", "一次通过率", "平均重试次数"]
    header += ["降级/失败率", "平均输入 tokens", "平均输出 tokens", "平均耗时（秒）"]
    note = (
        "按生成单元去重：对照组一次调用产出多个产物、几行共用同一份调用统计，只算一次；"
        "冻结评测集的生成统计来自冻结时的摘要，只用于展示，不计入花费。"
    )
    if not lines:
        return ["## 生成过程", "", "没有调用统计（节点评测用的是旧冻结目录）。", ""]
    return ["## 生成过程", "", note, "", *_table(header, lines)]


def _calibrations(evalruns: Path) -> list[tuple[str, dict]]:
    """全部一致程度文件：（variant, 内容）。旧的 agreement.json 不记 variant，当作“未知”。"""
    directory = evalruns / CALIBRATION_DIR
    found = []
    legacy = directory / LEGACY_AGREEMENT
    if legacy.is_file():
        found.append(("未知", json.loads(legacy.read_text(encoding="utf-8"))))
    for path in sorted(directory.glob("agreement-*.json")) if directory.is_dir() else []:
        data = json.loads(path.read_text(encoding="utf-8"))
        found.append((data.get("variant", path.stem.removeprefix("agreement-")), data))
    return found


def _rubric_label(data: dict) -> str:
    versions = data.get("rubric_versions")
    if not versions:
        return "未知"
    return "、".join(
        f"{node} 第 {'/'.join(map(str, found))} 版" for node, found in versions.items()
    )


def _agreement_section(evalruns: Path) -> list[str]:
    """按 variant 并列：评分卡改版、重评之后，一致程度有没有提高。"""
    total, detail = [], []
    for variant, data in _calibrations(evalruns):
        rubric = _rubric_label(data)
        for name, title in _AGREEMENT_TITLES.items():
            if name not in data:
                continue
            result = Agreement.model_validate(data[name])
            exact, within = f"{result.exact:.0%}", f"{result.within_one:.0%}"
            total.append([variant, title, rubric, str(result.n), exact, within])
            for metric, (n, e, w) in result.by_metric.items():
                detail.append([variant, title, metric, str(n), f"{e:.0%}", f"{w:.0%}"])
    if not total:  # 文件在但都没有配对，和没校准一样，不输出空表
        return ["## 评委与人工的一致程度", "", "尚未做人工校准。", ""]
    header = ["变体", "比较", "评分卡版本", "配对数", "完全相同", "相差不超过 1 分"]
    return [
        "## 评委与人工的一致程度",
        "",
        *_table(header, total),
        *_table(["变体", "比较", "指标", "配对数", "完全相同", "相差不超过 1 分"], detail),
    ]


def _revision_section(evalruns: Path) -> list[str]:
    """作者校准时顺带标的“要改几处”，按 variant、作品分列，口径见 eval/revisions.py。"""
    title = "## 作者要改几处（最终分镜）"
    calibrations = _calibrations(evalruns)
    if not calibrations:
        return [title, "", "尚未做人工校准。", ""]
    lines = []
    for variant, data in calibrations:
        found = data.get("revisions") or []
        for item in [found] if isinstance(found, dict) else found:  # 旧文件是单个汇总
            r = Revisions.model_validate(item)
            lines.append([variant, r.novel, str(r.episodes), str(r.total), f"{r.mean:.2f}"])
    if not lines:
        # 已经校准过、只是没填这两列：和“没校准”说法分开，免得读者误会
        return [title, "", "校准表格里，最终分镜（n5）没有填“要改吗 / 改几处”。", ""]
    header = ["变体", "作品", "有回答的集数", "合计要改几处", "每集平均要改几处"]
    return [title, "", *_table(header, lines)]


def _cost_section(evalruns: Path) -> list[str]:
    # 按调用记录汇总，不按结果行的 calls.cost：对照组一次调用对应多行，按行加会重复计算
    by_node: dict[tuple[str, str], float] = defaultdict(float)
    for experiment, record in call_records(evalruns):
        by_node[(experiment, record.get("node", "未知"))] += record.get("cost", 0.0)
    total = sum(by_node.values())
    judges = sum(c for (_, node), c in by_node.items() if node in JUDGE_NODES)
    lines = [[e, n, f"{c:.2f}"] for (e, n), c in sorted(by_node.items())]
    return [
        "## 累计花费（元）",
        "",
        *_table(["实验", "节点", "花费"], lines),
        f"评委合计 {judges:.2f} 元（节点 {'、'.join(JUDGE_NODES)}），其余 {total - judges:.2f} 元。",
        "",
        *_table(["项目", "元"], [["总计", f"{total:.2f}"]]),
        f"预算 {EVAL_BUDGET:.2f} 元，已用 {total / EVAL_BUDGET:.0%}。",
        "",
    ]


def build_report_data(evalruns: Path) -> str:
    groups = _grouped(evalruns) if evalruns.is_dir() else {}
    if not groups:
        raise ValueError(f"{evalruns} 不存在或没有任何评测结果，请先运行评测")
    parts = [HEADER, "", "# 评测数据表", ""]
    for section in (
        _metric_section(groups),
        _status_section(groups),
        _generation_section(groups),
        _agreement_section(evalruns),
        _revision_section(evalruns),
        _cost_section(evalruns),
    ):
        parts += section
    return "\n".join(parts)
