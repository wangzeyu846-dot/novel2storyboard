"""实验 1 的编排：拆节点一方和对照组各跑几次完整运行，再对两边的产物逐个出结果行、请评委。

对照组怎么跑在 baseline.py；拆节点一方直接调用生产的 run、rerun 和审核点 1 的确认，写在这里。

目录结构：
    <实验目录>/results.jsonl
    <实验目录>/<作品>/<pipeline|baseline>/r<N>/   一次完整运行的运行目录，含生成和评委的调用记录

跳过已完成、被打断的处理和重跑样本（experiments.py）一致：一次运行已有任何评委的结果行，
或者留有“生成完成”标记，说明生成已经完成，只评分、不重新生成（换评委时两个评委的分数才能
配对比较；评委这一步断网时也不白花生成的钱）；目录在却两者都没有，说明上次在生成途中被打断，
挪到旁边重新生成。
"""

import json
from dataclasses import dataclass
from pathlib import Path

from novel2storyboard.eval.baseline import (
    BASELINE,
    EPISODE_STEP,
    PIPELINE,
    PLAN_STEP,
    confirm_or_mark,
    episode_ids,
    episode_keys,
    new_run,
    run_baseline,
)
from novel2storyboard.eval.evalset import set_aside
from novel2storyboard.eval.experiments import row_ident
from novel2storyboard.eval.genstats import generation_stats
from novel2storyboard.eval.results import ExperimentError, ResultRow, append_row, read_rows
from novel2storyboard.eval.scoring import judged_row
from novel2storyboard.pipeline.config import PipelineConfig
from novel2storyboard.pipeline.cost import BudgetExceeded, MeteredLLM
from novel2storyboard.pipeline.llm import LLMClient, LLMResponse, Messages
from novel2storyboard.pipeline.nodes.n0_preprocess import Source
from novel2storyboard.pipeline.runner import rerun, run
from novel2storyboard.pipeline.store import SOURCE, RunStore
from novel2storyboard.pipeline.units import Stage2, stage1_keys

_MISSING = "产物缺失，原因没有记录"
# 一次完整运行的生成走完后写下的标记。不能用“各产物都在、状态不是失败”来判断：
# 对照组重试用尽、审核点 1 没通过时，产物缺失、状态为失败正是合法的终态
GENERATED_MARK = "generation_done.json"
_RESUME = "已完成的结果行都已保存，问题解决后重新运行同一命令会从这里继续"


@dataclass(frozen=True)
class CompareTask:
    """实验里还没做完的一次运行：哪一边、第几次、目录在哪、还要请评委评哪些产物。"""

    variant: str
    repeat: int
    dest: Path
    judge_keys: list[str] | None  # None 表示还没生成：生成之后，全部产物都要评

    @property
    def generate(self) -> bool:
        return self.judge_keys is None


def artifact_keys(store: RunStore, source: Source, episodes: int) -> list[str]:
    """一次运行要出结果行的全部产物，两边相同：各章理解、两份草稿、前几集的剧本和分镜。"""
    return [*stage1_keys(source), *episode_keys(episode_ids(store, episodes))]


def generation_unit(variant: str, key: str) -> str:
    """产物是哪一次生成调用产出的。拆节点一方一个产物一次；对照组一次调用产出好几个产物。"""
    if variant != BASELINE:
        return key
    if key.startswith(("n4/", "n5/")):
        return f"{EPISODE_STEP}/{key.split('/')[1]}"
    return PLAN_STEP


def _approved(_: object) -> bool:
    return True  # 费用已在命令行统一报价、确认过


class RunCostCap:
    """拆节点一方同一次完整运行（同一个运行目录）的全部 run、rerun 共用一个单次费用上限。

    生产的 run、rerun 每次都新建计量器，只算这一次 run 或 rerun 自己的花费；实验里一次完整
    运行要调一次 run 和好几次 rerun，上限会被反复重置。对照组整次运行只用一个计量器，
    这里按运行目录全部调用记录的累计花费判断，两边口径一致：超过上限后不再发起调用。
    """

    def __init__(self, inner: LLMClient, store: RunStore, config: PipelineConfig):
        self._inner, self._store, self._limit = inner, store, config.max_cost_per_run

    def complete(self, node: str, messages: Messages) -> LLMResponse:
        spent = self._store.total_cost()
        if spent > self._limit:
            raise BudgetExceeded(
                f"这次完整运行的累计估算费用约 {spent:.2f} 元，"
                f"超过了单次运行的费用上限 {self._limit:g} 元，已停止"
            )
        return self._inner.complete(node, messages)


def run_pipeline_side(
    source_file: Path, out: Path, llm: LLMClient, config: PipelineConfig, episodes: int = 3
) -> RunStore:
    """拆节点一方：照作者的用法走生产流程（new → run → 确认审核点 1 → 重跑），不做人工修改。

    第二段用 rerun 逐个生成前 episodes 集：run 会一路生成全部剧集，超出实验的范围和预算。
    整次运行共用一个单次费用上限（RunCostCap），不因为调用了好几次 rerun 而重置。
    生成途中失败（网络故障、超过单次费用上限）是临时问题，中断实验，不记成结果。
    """
    store = new_run(source_file, out)
    source = store.read(SOURCE, Source)
    llm = RunCostCap(llm, store, config)
    report = run(store, llm, config, approve_cost=_approved)
    if report.stopped_at != "review1":
        raise ExperimentError(
            f"拆节点一方没能跑到审核点 1，停在 {report.stopped_at}：{report.reason}。{_RESUME}"
        )
    if not confirm_or_mark(store, source, config, episodes):
        return store
    for key in episode_keys(Stage2.load(store).episode_ids()[:episodes]):
        report = rerun(store, key, llm, config, approve_cost=_approved)
        if not report.ran:
            raise ExperimentError(f"拆节点一方生成 {key} 失败：{report.reason}。{_RESUME}")
    return store


def _done_keys(
    out: Path, novel: str, variant: str, repeat: int, judge_node: str | None
) -> set[str]:
    """这次运行已有结果行的产物。judge_node 为 None 时不论是哪个评委评的。"""
    return {
        r.key
        for r in read_rows(out)
        if (r.experiment, r.novel, r.variant, r.repeat) == (out.name, novel, variant, repeat)
        and judge_node in (None, r.judge_node)
    }


def plan_compare(
    out: Path, novel: str, *, repeat: int, episodes: int, judge_node: str
) -> list[CompareTask]:
    """还没做完的运行，以及每次要不要重新生成。命令行用它报价，run_compare 照着执行。"""
    tasks = []
    for variant in (PIPELINE, BASELINE):
        for index in range(1, repeat + 1):
            dest = out / novel / variant / f"r{index}"
            generated = (dest / GENERATED_MARK).is_file()
            if not generated and not _done_keys(out, novel, variant, index, None):
                tasks.append(CompareTask(variant, index, dest, None))
                continue
            store = RunStore(dest)
            done = _done_keys(out, novel, variant, index, judge_node)
            keys = artifact_keys(store, store.read(SOURCE, Source), episodes)
            pending = [key for key in keys if key not in done]
            if pending:
                tasks.append(CompareTask(variant, index, dest, pending))
    return tasks


def judge_side(
    store: RunStore,
    out: Path,
    novel: str,
    variant: str,
    repeat: int,
    llm: LLMClient,
    config: PipelineConfig,
    *,
    episodes: int,
    judge_node: str = "judge",
) -> list[ResultRow]:
    """对一次完整运行的产物逐个出结果行，跳过这个评委已评过的。返回这次新完成的行。

    产物缺失（对照组某一步重试用尽、审核点 1 没通过）记为降级，原因取自产物的状态，不请评委。
    调用统计取产出它的那次生成：对照组一次调用产出好几个产物，这些行的调用统计相同。
    """
    source = store.read(SOURCE, Source)
    done = _done_keys(out, novel, variant, repeat, judge_node)
    rows: list[ResultRow] = []
    for key in artifact_keys(store, source, episodes):
        if key in done:
            continue
        unit = generation_unit(variant, key)
        ident = {**row_ident(out, novel, key, variant, repeat, judge_node), "generation_unit": unit}
        stats = generation_stats(store, unit, key)
        calls = stats.calls if stats else None
        version = calls.prompt_version if calls else None
        if store.exists(key):
            judge = MeteredLLM(llm, store, config)
            row = judged_row(store, key, judge, config, ident, stats, version)
        else:
            reason = store.state(key).failure or _MISSING
            row = ResultRow(
                **ident,
                status="degraded",
                reason=reason,
                metrics={},
                scores={},
                calls=calls,
                prompt_version=version,
                judge_cost=0.0,
            )
        append_row(out, row)
        rows.append(row)
    return rows


def run_compare(
    source_file: Path,
    novel: str,
    out: Path,
    llm: LLMClient,
    config: PipelineConfig,
    *,
    repeat: int,
    episodes: int,
    judge_node: str = "judge",
) -> list[ResultRow]:
    """两边各跑 repeat 次、每次生成到前 episodes 集的分镜，再请评委。返回这次新完成的结果行。"""
    rows: list[ResultRow] = []
    plan = plan_compare(out, novel, repeat=repeat, episodes=episodes, judge_node=judge_node)
    for task in plan:
        if task.generate:
            set_aside(task.dest)
            side = run_pipeline_side if task.variant == PIPELINE else run_baseline
            store = side(source_file, task.dest, llm, config, episodes)
            # 走到这里说明整次生成已经走完（中断都会抛错），评委断网后恢复时据此只补评委
            mark = {"episodes": episodes}
            (task.dest / GENERATED_MARK).write_text(json.dumps(mark) + "\n", encoding="utf-8")
        else:
            store = RunStore(task.dest)
        rows += judge_side(
            store,
            out,
            novel,
            task.variant,
            task.repeat,
            llm,
            config,
            episodes=episodes,
            judge_node=judge_node,
        )
    return rows
