"""命令行入口（设计文档 7.6）。

n2s new 小说.txt --run runs/我的作品     新建作品：切章、切段并打印结果
n2s run --run runs/我的作品              往下跑，到下一个审核点或出错处停下
n2s status --run runs/我的作品           查看每个产物的状态、提示、降级和过期标记
n2s approve review1 --run …             确认审核点 1
n2s approve E01 --run …                 确认第 1 集的审核点 2
n2s rerun n5/E01 --run … [--force]      重新生成某个产物
n2s keep n5/E01 --run …                 确认某个过期的产物仍然有效
"""

import argparse
import os
from collections.abc import Callable
from pathlib import Path

from dotenv import dotenv_values

from novel2storyboard.eval import cli as eval_cli
from novel2storyboard.pipeline.config import ConfigError, PipelineConfig, load_config
from novel2storyboard.pipeline.cost import CostEstimate
from novel2storyboard.pipeline.gates import reopen_edited_boards, review1_is_current
from novel2storyboard.pipeline.llm import LLMClient, OpenAICompatClient
from novel2storyboard.pipeline.nodes.n0_preprocess import Source, SourceError, describe, preprocess
from novel2storyboard.pipeline.project import initialize_project
from novel2storyboard.pipeline.review import (
    REVIEW1_STALE,
    ReviewResult,
    confirm_review1,
    confirm_review2,
)
from novel2storyboard.pipeline.runner import (
    RunReport,
    keep_as_valid,
    refresh_staleness,
    rerun,
    run,
)
from novel2storyboard.pipeline.store import (
    DEGRADED_FLAG,
    PLAN,
    SETTINGS,
    SOURCE,
    STATUS_LABELS,
    ArtifactError,
    RunStore,
    Status,
)
from novel2storyboard.schema import ProjectSettings, format_issues

Out = Callable[[str], None]


def make_client(config: PipelineConfig) -> LLMClient:
    """为命令行创建模型客户端，环境变量优先于 .env。"""
    return OpenAICompatClient(config, {**dotenv_values(".env"), **os.environ})


def _parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--run", dest="run_dir", default="runs/default", help="运行目录")
    common.add_argument("--config", default="n2s.toml", help="配置文件（TOML）")
    parser = argparse.ArgumentParser(prog="n2s", description="把小说改编成结构化分镜")
    commands = parser.add_subparsers(dest="command", required=True)
    new = commands.add_parser("new", parents=[common], help="新建作品")
    new.add_argument("source_file", help="小说原文（UTF-8 文本文件）")
    new.add_argument("--aspect", choices=["9:16", "16:9"], default="9:16", help="画幅比例")
    go = commands.add_parser("run", parents=[common], help="往下运行")
    go.add_argument("--yes", action="store_true", help="不询问，直接接受费用估算")
    commands.add_parser("status", parents=[common], help="查看状态")
    approve = commands.add_parser("approve", parents=[common], help="确认审核点")
    approve.add_argument("target", help="review1，或剧集编号（如 E01）")
    again = commands.add_parser("rerun", parents=[common], help="重新生成某个产物")
    again.add_argument("key", help="产物键，如 n1/ch01、n2/bible_draft、n4/E01、n5/E01")
    again.add_argument("--force", action="store_true", help="即使会覆盖人工修改也重跑")
    again.add_argument("--yes", action="store_true", help="不询问，直接接受费用估算")
    keep = commands.add_parser("keep", parents=[common], help="确认过期的产物仍然有效")
    keep.add_argument("key", help="产物键，如 n4/E01、n5/E01")
    eval_cli.add_parser(commands)
    return parser


def main(
    argv: list[str] | None = None,
    *,
    llm: LLMClient | None = None,
    out: Out = print,
    ask: Callable[[str], str] = input,
) -> int:
    """返回进程退出码：0 表示成功，1 表示有问题。llm、out、ask 可以替换，方便测试。"""
    args = _parser().parse_args(argv)
    if args.command == "eval":  # 评测命令不针对某个运行目录，不读 source
        return eval_cli.main(args, out, llm=llm, ask=ask)
    store = RunStore(Path(args.run_dir))
    try:
        if args.command == "new":
            return _new(args, store, out)
        source = store.read(SOURCE, Source)
        if args.command == "status":
            return _status(args, store, source, out)
        config = load_config(Path(args.config))
        if args.command == "approve":
            return _approve(args.target, store, source, config, out)
        if args.command == "keep":
            result = keep_as_valid(store, args.key, source, config)
            return _review_result(result, out, "已确认仍然有效")
        client = llm or make_client(config)

        def approve_cost(estimate: CostEstimate) -> bool:
            """调用付费接口之前，先打印费用估算，等作者确认。"""
            out(estimate.detail)
            return args.yes or ask("继续吗？输入 y 确认：").strip().lower() == "y"

        if args.command == "run":
            return _report(run(store, client, config, approve_cost=approve_cost), out)
        report = rerun(store, args.key, client, config, approve_cost=approve_cost, force=args.force)
        return _report(report, out, ok=bool(report.ran))
    except (ConfigError, ArtifactError, SourceError) as exc:
        out(f"出错了：{exc}")
        return 1


def _new(args: argparse.Namespace, store: RunStore, out: Out) -> int:
    if store.exists(SOURCE):
        out(f"运行目录 {store.root} 里已经存在一个作品，请换一个目录")
        return 1
    try:
        text = Path(args.source_file).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        out(f"读不了原文文件 {args.source_file}：{exc}。请确认文件存在，并且是 UTF-8 编码的文本")
        return 1
    source = preprocess(text)
    initialize_project(store, source, ProjectSettings(aspect_ratio=args.aspect))
    out(describe(source))
    out(f"已创建运行目录：{store.root}。请检查上面的切章结果，没问题就执行 run")
    return 0


def _report(report: RunReport, out: Out, ok: bool = True) -> int:
    if report.ran:
        out(f"本次生成：{'、'.join(report.ran)}")
    for key, reason in report.stale:
        out(f"已过期：{key}（{reason}）")
    failed = report.stopped_at not in ("cost", "review1", "review2", "done") and not report.ran
    out(f"{'停在' if not failed else '未完成'}：{report.stopped_at}。{report.reason}")
    return 0 if ok and not failed else 1


def _review_result(result: ReviewResult, out: Out, success: str) -> int:
    for warning in result.warnings:
        out(f"提示：{warning}")
    if result.ok:
        out(success)
        return 0
    out("没有通过，请先处理这些问题：")
    out(format_issues(result.issues, limit=50))
    return 1


def _approve(target: str, store: RunStore, source: Source, config: PipelineConfig, out: Out) -> int:
    if target == "review1":
        result = confirm_review1(store, source, config)
        return _review_result(result, out, "审核点 1 已确认，可以继续执行 run 生成剧本和分镜")
    result = confirm_review2(store, target, source, config)
    return _review_result(result, out, f"{target} 的分镜已确认，全部镜头标为“已审核”")


def _status(args: argparse.Namespace, store: RunStore, source: Source, out: Out) -> int:
    for key in reopen_edited_boards(store):
        out(f"注意：{key} 在确认之后又被改过，已退回“等待审核”")
    try:
        refresh_staleness(store, source, load_config(Path(args.config)))
    except (ConfigError, ArtifactError) as exc:
        out(f"（没能刷新过期标记：{exc}）")
    if store.exists(PLAN) and not review1_is_current(store):
        out(f"注意：{REVIEW1_STALE}")
    out(describe(source))
    for key in store.keys(""):
        if key in (SOURCE, SETTINGS) or key.endswith(".pristine"):
            continue
        state = store.state(key)
        flags = DEGRADED_FLAG if state.degraded and state.status != Status.APPROVED else ""
        out(f"[{STATUS_LABELS[state.status]}] {key}{flags}")
        if state.stale_reason:
            out(f"    已过期：{state.stale_reason}")
        if state.failure:
            out(f"    失败原因：{state.failure}")
        for warning in state.warnings:
            out(f"    提示：{warning}")
    out(f"累计估算费用：{store.total_cost():.2f} 元")
    return 0
