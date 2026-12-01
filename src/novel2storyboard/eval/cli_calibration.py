"""人工校准命令（从 cli.py 拆出，保持单文件不超过 300 行）。

n2s eval sheet --from evalruns/nodes_aq --out docs/eval/calibration.csv   导出打分表格
n2s eval agree --sheet docs/eval/calibration.csv                          算评委和人的一致程度

两个命令都不调用模型，不花钱。
"""

import argparse
import json
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from novel2storyboard.eval.agreement import Agreement, compare_runs, node_of
from novel2storyboard.eval.calibration import agreement, export_sheet, import_sheet, write_safely
from novel2storyboard.eval.results import ResultRow, read_rows
from novel2storyboard.eval.revisions import revision_summary

Out = Callable[[str], None]
DEFAULT_FROM = "evalruns/nodes_aq"
CALIBRATION_DIR = Path("evalruns") / "calibration"


def agreement_file(variant: str) -> Path:
    """每个 variant 一个文件：评分卡改版前后的一致程度要并列比较，不能互相覆盖。"""
    # 带斜杠会被存进子目录，报告只读顶层文件，就会漏掉这次校准；所以直接拒绝
    if any(sep in variant for sep in ("/", "\\")) or variant in ("", ".", ".."):
        raise ValueError(f"variant 名“{variant}”不能含斜杠，也不能为空，请换一个名字（比如 v2）")
    return CALIBRATION_DIR / f"agreement-{variant}.json"


COMMANDS = ("sheet", "agree")


def add_parsers(actions) -> None:
    source = argparse.ArgumentParser(add_help=False)
    source.add_argument(
        "--from",
        dest="sources",
        action="append",
        help=f"结果目录，可重复（默认 {DEFAULT_FROM}）",
    )
    source.add_argument("--variant", default="frozen", help="只用这个变体的结果行（默认 frozen）")
    sheet = actions.add_parser("sheet", parents=[source], help="导出人工打分表格")
    sheet.add_argument("--out", default="docs/eval/calibration.csv", help="表格输出路径")
    sheet.add_argument("--n", type=int, default=30, help="抽样条数")
    sheet.add_argument("--seed", type=int, default=0, help="随机种子")
    agree = actions.add_parser("agree", parents=[source], help="导入打分表格，算一致程度")
    agree.add_argument("--sheet", required=True, help="作者填好的表格")


def main(args: argparse.Namespace, out: Out) -> int:
    rows: list[ResultRow] = []
    for directory in args.sources or [DEFAULT_FROM]:
        rows += read_rows(Path(directory))
    if args.eval_command == "sheet":
        export_sheet(rows, Path(args.out), n=args.n, seed=args.seed, variant=args.variant)
        out(f"已导出打分表格 {args.out}，请逐条填“同意吗”，不同意的再填“我的分数”")
        # 口径见 eval/revisions.py：同一集多行取最大值，所以各行填同一个总数即可
        out("“改几处”请填这一集（或这一产物）总共要改几处；同一集有多行时，每行填同一个数")
        return 0
    return _agree(Path(args.sheet), rows, args.variant, out)


def _agree(sheet: Path, rows: list[ResultRow], variant: str, out: Out) -> int:
    labels, problems = import_sheet(sheet)
    for problem in problems:
        out(f"表格问题：{problem}")
    out(f"读到 {len(labels)} 条人工标注，{len(problems)} 处问题")
    chosen = [r for r in rows if r.variant == variant]
    groups = {
        "judge_vs_human": ("judge 与人工", agreement(labels, rows, "judge", variant)),
        "judge_cross_vs_human": (
            "judge_cross 与人工",
            agreement(labels, rows, "judge_cross", variant),
        ),
        "judge_vs_judge_cross": (
            "judge 与 judge_cross",
            compare_runs(_by_judge(chosen, "judge"), _by_judge(chosen, "judge_cross")),
        ),
    }
    payload: dict = {
        "variant": variant,
        "sheet": sheet.name,
        "imported_at": datetime.now().isoformat(timespec="seconds"),
        "rubric_versions": _rubric_versions(chosen),
    }
    for name, (title, result) in groups.items():
        if result.n == 0:
            out(f"{title}：没有可比较的配对，跳过")
            continue
        payload[name] = result.model_dump(mode="json")
        _print(title, result, out)
    revisions, notes = revision_summary(labels, chosen)
    for note in notes:
        out(f"要改几处：{note}")
    if not revisions:
        out("最终分镜（n5）没有可统计的“要改吗 / 改几处”，不统计每集要改几处")
    for found in revisions:
        out(f"最终分镜（{found.novel}）：{found.episodes} 集，每集平均要改 {found.mean:.2f} 处")
    payload["revisions"] = [found.model_dump(mode="json") for found in revisions]
    path = agreement_file(variant)
    write_safely(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    out(f"结果写在 {path}")
    return 0


def _by_judge(rows: list[ResultRow], judge_node: str) -> list[ResultRow]:
    return [r for r in rows if r.judge_node == judge_node]


def _rubric_versions(rows: list[ResultRow]) -> dict[str, list[int]]:
    """这批评分用的评分卡版本（节点 → 版本列表），和一致程度一起存下，改版前后才分得清。"""
    versions: dict[str, set[int]] = {}
    for row in rows:
        if row.rubric_version is not None:
            versions.setdefault(node_of(row.key), set()).add(row.rubric_version)
    return {node: sorted(found) for node, found in sorted(versions.items())}


def _print(title: str, result: Agreement, out: Out) -> None:
    out(
        f"{title}：{result.n} 对，完全一致 {result.exact:.0%}，相差不超过 1 分 {result.within_one:.0%}"
    )
    out("| 指标 | 配对数 | 完全一致 | 相差不超过 1 分 |")
    out("| --- | --- | --- | --- |")
    for metric, (n, exact, within_one) in result.by_metric.items():
        out(f"| {metric} | {n} | {exact:.0%} | {within_one:.0%} |")
