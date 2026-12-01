"""评测命令行。

n2s eval freeze --run runs/aq_a --name aq                 把运行目录冻结为评测集
n2s eval judge --set aq [--judge judge_cross]             节点评测：请评委评冻结的产物
n2s eval rerun --set aq --keys n3/plan_draft --variant n3_v4 \\
    --prompts evalsets/prompt_variants/n3_v4 --repeat 3   重跑样本：重新生成后再评
n2s eval compare --source evalsets/webnovel/novel.txt --repeat 3   实验 1：拆节点 vs 一次生成
n2s eval prepare --run runs/aq_a --episodes 8                冻结前补生成（见 cli_prepare.py）
n2s eval sheet / agree                                    人工校准（见 cli_calibration.py，不花钱）
n2s eval report                                           汇总 evalruns/ 成 Markdown 数据表（不花钱）

judge、rerun、compare、prepare 会调用付费接口：先打印报价和“已花费 / 预算”，超预算直接停下，
否则等确认。
"""

import argparse
from collections import Counter
from pathlib import Path

from novel2storyboard.eval import cli_calibration, cli_prepare
from novel2storyboard.eval.baseline import EPISODE_STEP, PLAN_STEP
from novel2storyboard.eval.budget import EVAL_BUDGET, estimate_compare, estimate_experiment, spent
from novel2storyboard.eval.cli_common import EVALRUNS_DIR, Ask, Out, gate, guarded, real_client
from novel2storyboard.eval.compare import plan_compare, run_compare
from novel2storyboard.eval.evalset import EvalsetError, freeze_run, load_samples
from novel2storyboard.eval.experiments import (
    RESULTS_FILE,
    ExperimentError,
    ResultRow,
    judge_frozen,
    pending_judge,
    plan_rerun,
    rerun_samples,
)
from novel2storyboard.eval.report import build_report_data
from novel2storyboard.pipeline.config import ConfigError, load_config
from novel2storyboard.pipeline.cost import BudgetExceeded
from novel2storyboard.pipeline.llm import LLMClient, LLMError
from novel2storyboard.pipeline.nodes.n0_preprocess import SourceError, preprocess
from novel2storyboard.pipeline.store import ArtifactError

EVALSETS_DIR = Path("evalsets")
_STATUS_LABELS = {
    "ok": "正常",
    "degraded": "降级",
    "refused": "无法运行",
    "judge_failed": "评委失败",
}


def add_parser(commands) -> None:
    """在主命令行里注册 eval 子命令。"""
    evaluate = commands.add_parser("eval", help="评测相关命令")
    actions = evaluate.add_subparsers(dest="eval_command", required=True)
    freeze = actions.add_parser("freeze", help="把运行目录冻结为评测集")
    freeze.add_argument("--run", dest="run_dir", required=True, help="要冻结的运行目录")
    freeze.add_argument("--name", required=True, help="作品名，写入 evalsets/<作品名>/run/")

    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("--judge", default="judge", help="评委节点：judge 或 judge_cross")
    shared.add_argument("--name", help="实验名，结果写进 evalruns/<实验名>/results.jsonl")
    shared.add_argument("--config", default="n2s.toml", help="配置文件（TOML）")
    shared.add_argument("--yes", action="store_true", help="不询问，直接接受报价")
    common = argparse.ArgumentParser(add_help=False, parents=[shared])
    common.add_argument("--set", dest="evalset", required=True, help="评测集，即 evalsets/<名字>/")
    judge = actions.add_parser(
        "judge", parents=[common], help="节点评测：请评委评冻结的产物（会调用付费接口）"
    )
    judge.add_argument("--keys", nargs="+", help="只评这些产物（默认评样本清单里的全部）")
    judge.add_argument("--variant", default="frozen", help="同一批样本再评一次时换个名字")
    again = actions.add_parser(
        "rerun", parents=[common], help="重跑样本：重新生成后再评（会调用付费接口）"
    )
    again.add_argument("--keys", nargs="+", required=True, help="要重新生成的产物")
    again.add_argument("--variant", required=True, help="变体名，比如 n3_v4")
    again.add_argument("--prompts", help="Prompt 变体目录，里面的 Prompt 临时替换生产版本")
    again.add_argument("--repeat", type=int, default=1, help="每个样本重跑几次")
    versus = actions.add_parser(
        "compare", parents=[shared], help="实验 1：拆节点 vs 一次生成（会调用付费接口）"
    )
    versus.add_argument("--source", required=True, help="小说原文，作品名取它所在的目录名")
    versus.add_argument("--repeat", type=int, default=3, help="两边各跑几次")
    versus.add_argument("--episodes", type=int, default=3, help="每次生成到前几集的分镜")
    cli_calibration.add_parsers(actions)
    cli_prepare.add_parser(actions)
    report = actions.add_parser("report", help="汇总评测结果成 Markdown 数据表（不花钱）")
    report.add_argument("--evalruns", default=str(EVALRUNS_DIR), help="评测运行目录")
    report.add_argument("--out", default="docs/eval/report-data.md", help="数据表输出路径")


def main(
    args: argparse.Namespace,
    out: Out = print,
    *,
    llm: LLMClient | None = None,
    ask: Ask = input,
) -> int:
    """llm、out、ask 可以替换，方便测试（和流水线命令一致）。"""
    try:
        if args.eval_command == "freeze":
            dest = EVALSETS_DIR / args.name / "run"
            freeze_run(Path(args.run_dir), dest)
            out(
                f"已冻结 {args.run_dir} 到 {dest}（未复制调用记录；Prompt 版本见 prompt_versions.json，"
                "生成统计见 generation_stats.json）"
            )
            return 0
        if args.eval_command == "report":
            text = build_report_data(Path(args.evalruns))
            try:
                Path(args.out).parent.mkdir(parents=True, exist_ok=True)
                Path(args.out).write_text(text, encoding="utf-8")
            except OSError as exc:
                raise ValueError(f"写不了 {args.out}：{exc.strerror or exc}") from exc
            out(f"已生成评测数据表 {args.out}")
            return 0
        if args.eval_command in cli_calibration.COMMANDS:
            return cli_calibration.main(args, out)
        if args.eval_command == "compare":
            return _compare(args, out, llm, ask)
        if args.eval_command == "prepare":
            return cli_prepare.main(args, out, llm, ask)
        return _experiment(args, out, llm, ask)
    except (
        EvalsetError,
        ExperimentError,
        ConfigError,
        ArtifactError,
        SourceError,
        ValueError,
    ) as exc:
        out(f"出错了：{exc}")
        return 1
    except (LLMError, BudgetExceeded) as exc:
        out(f"已中断：{exc}。已完成的结果行都已保存，重新运行同一命令会跳过它们")
        return 1


def _experiment(args: argparse.Namespace, out: Out, llm: LLMClient | None, ask: Ask) -> int:
    evalset = EVALSETS_DIR / args.evalset
    novel = args.evalset
    prefix = "nodes" if args.eval_command == "judge" else "rerun"
    experiment = EVALRUNS_DIR / (args.name or f"{prefix}_{novel}")
    config = load_config(Path(args.config))
    if args.judge not in config.nodes:
        out(f"出错了：配置文件里没有评委节点 {args.judge}，请在 [nodes.{args.judge}] 里指定模型")
        return 1
    prompts = Path(args.prompts) if getattr(args, "prompts", None) else None
    if prompts is not None and not prompts.is_dir():
        out(f"出错了：找不到 Prompt 变体目录 {prompts}")
        return 1

    if args.eval_command == "judge":
        keys = args.keys or [sample.key for sample in load_samples(evalset)]
        todo = pending_judge(experiment, novel, keys, variant=args.variant, judge_node=args.judge)
        estimate = estimate_experiment(evalset, config, judge_keys=todo, judge_node=args.judge)
    else:
        if args.repeat < 1:
            out(f"出错了：--repeat 必须是不小于 1 的整数，现在是 {args.repeat}")
            return 1
        tasks = plan_rerun(
            experiment,
            novel,
            args.keys,
            variant=args.variant,
            repeat=args.repeat,
            judge_node=args.judge,
        )
        todo = [task.key for task in tasks]
        # 已经由别的评委评过的副本不再生成，报价只算真正要生成的部分
        estimate = estimate_experiment(
            evalset,
            config,
            judge_keys=[task.key for task in tasks if task.judge],
            rerun_keys=[task.key for task in tasks if task.generate],
            judge_node=args.judge,
            prompt_dir=prompts,
        )
    if not todo:
        out(f"实验 {experiment.name} 的这些样本都已完成，不需要调用模型")
        return 0
    hint = "可以用 --keys 减少样本" + ("、减小 --repeat" if args.eval_command == "rerun" else "")
    if (stop := gate(estimate, args, out, ask, hint=hint)) is not None:
        return stop

    client = guarded(real_client(llm, config), config)
    if args.eval_command == "judge":
        rows = judge_frozen(
            evalset, novel, experiment, client, config, args.judge, args.keys, args.variant
        )
    else:
        rows = rerun_samples(
            evalset,
            novel,
            args.keys,
            experiment,
            client,
            config,
            variant=args.variant,
            repeat=args.repeat,
            prompt_dir=prompts,
            judge_node=args.judge,
        )
    _summary(rows, experiment, out)
    return 0


def _compare(args: argparse.Namespace, out: Out, llm: LLMClient | None, ask: Ask) -> int:
    source_file = Path(args.source)
    novel = source_file.resolve().parent.name  # evalsets/webnovel/novel.txt → webnovel
    experiment = EVALRUNS_DIR / (args.name or f"compare_{novel}")
    config = load_config(Path(args.config))
    missing = [node for node in (args.judge, PLAN_STEP, EPISODE_STEP) if node not in config.nodes]
    if missing:
        out(f"出错了：配置文件里没有节点 {'、'.join(missing)}，请在 [nodes.<节点名>] 里指定模型")
        return 1
    for option, value in (("--repeat", args.repeat), ("--episodes", args.episodes)):
        if value < 1:
            out(f"出错了：{option} 必须是不小于 1 的整数，现在是 {value}")
            return 1
    try:
        source = preprocess(source_file.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as exc:
        out(f"出错了：读不了原文文件 {source_file}：{exc}。请确认文件存在，并且是 UTF-8 编码的文本")
        return 1

    episodes, judge_node = args.episodes, args.judge
    tasks = plan_compare(
        experiment, novel, repeat=args.repeat, episodes=episodes, judge_node=judge_node
    )
    if not tasks:
        out(f"实验 {experiment.name} 的这些运行都已完成，不需要调用模型")
        return 0
    estimate = estimate_compare(source, config, tasks, episodes=episodes, judge_node=judge_node)
    hint = "可以减小 --repeat 或 --episodes"
    if (stop := gate(estimate, args, out, ask, hint=hint)) is not None:
        return stop
    rows = run_compare(
        source_file,
        novel,
        experiment,
        guarded(real_client(llm, config), config),
        config,
        repeat=args.repeat,
        episodes=episodes,
        judge_node=judge_node,
    )
    _summary(rows, experiment, out)
    return 0


def _summary(rows: list[ResultRow], experiment: Path, out: Out) -> None:
    counts = Counter(row.status for row in rows)
    parts = "、".join(f"{_STATUS_LABELS[s]} {n} 行" for s, n in sorted(counts.items()))
    out(f"本次完成 {len(rows)} 行（{parts or '无'}），结果写在 {experiment / RESULTS_FILE}")
    for row in rows:
        if row.status in ("refused", "judge_failed"):
            label = _STATUS_LABELS[row.status]
            out(f"  {label}：{row.key}（{row.variant} 第 {row.repeat} 次）{row.reason}")
    out(f"评测累计花费约 {spent(EVALRUNS_DIR):.2f} 元 / 预算 {EVAL_BUDGET:g} 元")
