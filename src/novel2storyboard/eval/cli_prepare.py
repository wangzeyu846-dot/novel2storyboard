"""冻结评测集之前的补生成（实现计划任务 4 步骤 5，收成一条命令）。

n2s eval prepare --run runs/aq_a [--source 小说.txt] [--episodes 8] [--yes]

- 运行目录不存在且给了 --source：新建（同 n2s new）；
- 往下运行到审核点 1；审核点 1 没确认时直接确认、不做人工修改（实现计划的既定决定）；
- 用生产的 rerun 生成前 --episodes 集里还没有的剧本和分镜。

会调用付费接口：先报价、按评测预算关口放行（ADR-020）、等确认。每次真实调用另在
evalruns/prep/<运行目录名>/calls/ 写一条不含对话的费用记录（见 ledger.py），计入评测阶段的
累计花费和报告；运行目录自己的完整调用记录照常写，以前的历史调用不进账。
"""

import argparse
from pathlib import Path

from novel2storyboard.eval.baseline import episode_keys, new_run
from novel2storyboard.eval.cli_common import EVALRUNS_DIR, Ask, Out, gate, guarded, real_client
from novel2storyboard.eval.ledger import LedgerLLM
from novel2storyboard.pipeline.config import PipelineConfig, load_config
from novel2storyboard.pipeline.cost import (
    CostEstimate,
    Unit,
    estimate_unit,
    estimate_unit_cost,
    expected_cost,
    middle_episode_chars,
    worst_cost,
)
from novel2storyboard.pipeline.gates import review1_is_current
from novel2storyboard.pipeline.llm import LLMClient
from novel2storyboard.pipeline.nodes.n0_preprocess import Source
from novel2storyboard.pipeline.review import confirm_review1
from novel2storyboard.pipeline.runner import rerun, run
from novel2storyboard.pipeline.staleness import refresh_staleness
from novel2storyboard.pipeline.store import SOURCE, RunStore, Status
from novel2storyboard.pipeline.units import Stage2, stage1_keys

LEDGER_DIR = "prep"


def add_parser(actions) -> None:
    prepare = actions.add_parser(
        "prepare", help="冻结前补生成：跑到审核点 1、确认，再补前几集（会调用付费接口）"
    )
    prepare.add_argument("--run", dest="run_dir", required=True, help="运行目录，如 runs/aq_a")
    prepare.add_argument("--source", help="运行目录不存在时，用这个小说原文新建")
    prepare.add_argument("--episodes", type=int, default=8, help="补到前几集（默认 8）")
    prepare.add_argument("--config", default="n2s.toml", help="配置文件（TOML）")
    prepare.add_argument("--yes", action="store_true", help="不询问，直接接受报价")


def _approved(_: object) -> bool:
    return True  # 费用已在命令开头统一报价、确认过


def _pending(store: RunStore, key: str) -> bool:
    """缺的、失败的、过期的都要补：过期的和当前分集计划对不上，冻结进评测集会冤枉流水线。"""
    if not store.exists(key):
        return True
    state = store.state(key)
    return state.status == Status.FAILED or bool(state.stale_reason)


def _degraded_drafts(store: RunStore, source: Source) -> list[str]:
    """降级成保底模板的第一段草稿：审核点 1 没法自动确认它，必须先重做。"""
    return [k for k in stage1_keys(source) if store.exists(k) and store.state(k).degraded]


def _todo(store: RunStore, episodes: int) -> list[str]:
    """审核点 1 确认之后，前 episodes 集里要补的剧本和分镜，按生成顺序。"""
    ids = Stage2.load(store).episode_ids()[:episodes]
    return [key for key in episode_keys(ids) if _pending(store, key)]


def _stage1_unit(key: str, source: Source) -> Unit:
    node = key.split("/", 1)[0]
    chapter = int(key.removeprefix("n1/ch")) if node == "n1" else None
    return estimate_unit(node, source, chapter)


def _estimate(
    store: RunStore, source: Source, config: PipelineConfig, episodes: int
) -> CostEstimate:
    """审核点 1 确认前只知道第一段还差什么，后几集按一集目标字数的中间值估。"""
    if review1_is_current(store):
        parts = [estimate_unit_cost(source, config, key, store) for key in _todo(store, episodes)]
    else:
        redo = set(_degraded_drafts(store, source))
        units = [
            _stage1_unit(key, source)
            for key in stage1_keys(source)
            if _pending(store, key) or key in redo
        ]
        chars = middle_episode_chars(config)
        units += [
            estimate_unit(n, source, episode_chars=chars)
            for _ in range(episodes)
            for n in ("n4", "n5")
        ]
        attempts = config.max_repair_retries + 1
        parts = [
            CostEstimate(1, attempts, worst_cost(config, *u), "", expected_cost(config, *u))
            for u in units
        ]
    calls, max_calls = sum(p.calls for p in parts), sum(p.max_calls for p in parts)
    expected, worst = sum(p.expected_cost for p in parts), sum(p.max_cost for p in parts)
    detail = (
        f"补生成（前 {episodes} 集）还需要调用模型 {calls} 次，一切顺利时预计约 {expected:.2f} 元；"
        f"如果每次都重试到上限，最多 {max_calls} 次、最坏约 {worst:.2f} 元（粗略估算）。"
    )
    return CostEstimate(calls, max_calls, worst, detail, expected)


def main(args: argparse.Namespace, out: Out, llm: LLMClient | None, ask: Ask) -> int:
    run_dir = Path(args.run_dir)
    if args.episodes < 1:
        out(f"出错了：--episodes 必须是不小于 1 的整数，现在是 {args.episodes}")
        return 1
    if run_dir.resolve().is_relative_to(EVALRUNS_DIR.resolve()):
        out(f"出错了：运行目录不能放在 {EVALRUNS_DIR}/ 下，否则它的调用记录会和费用记录重复记账")
        return 1
    config = load_config(Path(args.config))
    store = RunStore(run_dir)
    if not store.exists(SOURCE):
        if not args.source:
            out(f"出错了：{run_dir} 还不是运行目录，请用 --source 指定小说原文来新建")
            return 1
        store = new_run(Path(args.source), run_dir)
        out(f"已新建运行目录 {run_dir}")
    source = store.read(SOURCE, Source)
    refresh_staleness(store, source, config)  # 报价前先算清哪些过期了，报价才准
    estimate = _estimate(store, source, config, args.episodes)
    if estimate.calls == 0:
        out(f"{run_dir} 前 {args.episodes} 集的剧本和分镜都已齐全，不需要调用模型")
        return 0
    if (stop := gate(estimate, args, out, ask, hint="可以减小 --episodes")) is not None:
        return stop
    ledger = EVALRUNS_DIR / LEDGER_DIR / run_dir.name
    client = guarded(LedgerLLM(real_client(llm, config), ledger, config), config)
    return _generate(store, source, client, config, args.episodes, out)


def _generate(
    store: RunStore,
    source: Source,
    client: LLMClient,
    config: PipelineConfig,
    episodes: int,
    out: Out,
) -> int:
    if not review1_is_current(store):
        for key in _degraded_drafts(store, source):
            # 只重做一次：再降级说明不是偶然，反复重试只会白花钱，交给作者处理
            report = rerun(store, key, client, config, approve_cost=_approved)
            if not report.ran or store.state(key).degraded:
                out(
                    f"出错了：{key} 重做后仍然降级，请人工处理后再运行：{report.reason or '重试用尽'}"
                )
                return 1
            out(f"已重做降级的草稿 {key}")
        report = run(store, client, config, approve_cost=_approved)
        if report.stopped_at != "review1":
            out(f"出错了：没能跑到审核点 1，停在 {report.stopped_at}：{report.reason}")
            return 1
        result = confirm_review1(store, source, config)
        if not result.ok:
            problems = "；".join(f"{i.where}：{i.message}" for i in result.issues[:5])
            out(f"出错了：审核点 1 没能自动确认：{problems}")
            return 1
        out("审核点 1 已直接确认（没有人工修改）")
    done: list[str] = []
    # 每补一个就重新看一遍：剧本重做之后，同一集的分镜会随之过期，要接着补
    while todo := [key for key in _todo(store, episodes) if key not in done]:
        key = todo[0]
        report = rerun(store, key, client, config, approve_cost=_approved)
        if not report.ran:
            out(f"出错了：生成 {key} 失败：{report.reason}。重新运行同一命令会从这里继续")
            return 1
        done.append(key)
        refresh_staleness(store, source, config)
    out(f"已补生成 {len(done)} 个产物：{'、'.join(done) or '无'}")
    return 0
