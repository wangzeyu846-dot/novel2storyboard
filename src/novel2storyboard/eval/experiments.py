"""实验运行器：节点评测（只请评委评冻结的产物）和重跑样本（复制冻结目录、重新生成、再评）。

每个结果写成一行，追加到 <实验目录>/results.jsonl，实验名就是实验目录的名字。
同一行（实验、作品、产物、变体、第几次、评委）只做一次：评测跑到一半被打断（网络故障、
超预算、手动中断）时，重新运行同一命令会跳过已完成的行，已花的钱不重复花。
生成已经完成、只是评委还没评完就被打断的副本，恢复时直接复用，只补评委。

目录结构：
    <实验目录>/results.jsonl                         结果行
    <实验目录>/judge/<作品>/calls/                    节点评测的评委调用记录（冻结目录只读）
    <实验目录>/<作品>/<产物键，/换成__>/<变体>/r<N>/   重跑样本的工作副本，含生成和评委的调用记录
"""

import json
from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path

from novel2storyboard.eval.calls import CALLS_DIR, generation_finished, read_call_records
from novel2storyboard.eval.evalset import (
    VERSIONS_FILE,
    clone_for_sample,
    load_samples,
    set_aside,
)
from novel2storyboard.eval.genstats import generation_stats, load_generation_stats
from novel2storyboard.eval.results import (
    FROZEN_REPEAT,
    RESULTS_FILE,
    ExperimentError,
    ResultRow,
    append_row,
    copy_rows,
    pending_judge,
    pending_rerun,
    read_rows,
)
from novel2storyboard.eval.scoring import judged_row
from novel2storyboard.pipeline.config import PipelineConfig
from novel2storyboard.pipeline.cost import MeteredLLM
from novel2storyboard.pipeline.llm import LLMClient
from novel2storyboard.pipeline.repair import prompt_override
from novel2storyboard.pipeline.runner import COST_DECLINED, rerun
from novel2storyboard.pipeline.store import RunStore, Status

# 结果行的定义和读写在 results.py；从这里一并导出，调用方只需认这一个模块
__all__ = [
    "RESULTS_FILE",
    "ExperimentError",
    "ResultRow",
    "judge_frozen",
    "judged_row",
    "pending_judge",
    "pending_rerun",
    "plan_rerun",
    "read_rows",
    "rerun_samples",
    "row_ident",
]

# ---- 节点评测 ----


def _frozen_versions(evalset: Path) -> dict[str, int | None]:
    path = evalset / "run" / VERSIONS_FILE
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def judge_frozen(
    evalset: Path,
    novel: str,
    out: Path,
    llm: LLMClient,
    config: PipelineConfig,
    judge_node: str = "judge",
    keys: list[str] | None = None,
    variant: str = "frozen",
) -> list[ResultRow]:
    """节点评测：只请评委评冻结的产物，不重新生成。返回这次新完成的结果行。

    冻结目录只读；评委的调用记录写进 out/judge/<作品>/，否则下一次复制冻结目录时
    会把评委记录带进工作副本，冻结目录也就不再是“冻结”的了。
    """
    frozen = RunStore(evalset / "run")
    versions = _frozen_versions(evalset)
    stats = load_generation_stats(evalset / "run")
    judge = MeteredLLM(llm, RunStore(out / "judge" / novel), config)
    wanted = keys if keys is not None else [sample.key for sample in load_samples(evalset)]
    rows = []
    for key in pending_judge(out, novel, wanted, variant=variant, judge_node=judge_node):
        ident = row_ident(out, novel, key, variant, FROZEN_REPEAT, judge_node)
        # 冻结目录没有调用记录：生成统计和 Prompt 版本取冻结时留下的摘要
        row = judged_row(frozen, key, judge, config, ident, stats.get(key), versions.get(key))
        append_row(out, row)
        rows.append(row)
    return rows


def row_ident(out: Path, novel: str, key: str, variant: str, repeat: int, judge_node: str) -> dict:
    return {
        "experiment": out.name,
        "novel": novel,
        "key": key,
        "variant": variant,
        "repeat": repeat,
        "judge_node": judge_node,
        "generation_unit": key,  # 拆节点一方一个产物一次生成；对照组由 compare.py 改写
    }


# ---- 重跑样本 ----


@dataclass(frozen=True)
class RerunTask:
    """重跑实验里还没完成的一行：哪个产物、第几次、副本在哪、副本以前有没有结果行。"""

    key: str
    repeat: int
    dest: Path
    previous: ResultRow | None  # 副本目录还在、且已有其他评委的结果行时，取其中一行
    # 副本里的生成已经完成、只是还没有结果行（上次在评委这一步被打断）
    generated: bool = False

    @property
    def generate(self) -> bool:
        return self.previous is None and not self.generated

    @property
    def judge(self) -> bool:
        # 以前被拒绝的副本里没有新产物，换哪个评委都没东西可评
        return self.previous is None or self.previous.status != "refused"


def plan_rerun(
    out: Path, novel: str, keys: list[str], *, variant: str, repeat: int, judge_node: str
) -> list[RerunTask]:
    """还没完成的行，以及每一行要不要重新生成。命令行用它报价，rerun_samples 照着执行。"""
    tasks = []
    pending = pending_rerun(out, novel, keys, variant=variant, repeat=repeat, judge_node=judge_node)
    for key, index in pending:
        dest = out / novel / key.replace("/", "__") / variant / f"r{index}"
        rows = copy_rows(out, novel, key, variant, index) if dest.is_dir() else []
        generated = not rows and dest.is_dir() and _generated(RunStore(dest), key)
        tasks.append(RerunTask(key, index, dest, rows[0] if rows else None, generated))
    return tasks


def _generated(store: RunStore, key: str) -> bool:
    """副本里这个产物已经完整生成：产物在、状态不是失败、这次生成的调用记录以小结结尾。

    不能只看有没有结果行：生成完、评委还没评完就断网时也没有结果行，重新生成会白花钱，
    还会把已经生成的样本换成另一份随机输出。
    """
    if not store.exists(key) or store.state(key).status == Status.FAILED:
        return False
    return generation_finished(read_call_records(store.root / CALLS_DIR).get(key, []))


def _fresh_copy(evalset: Path, dest: Path) -> RunStore:
    """复制一份新的工作副本。目录已存在、生成却没完成，说明上次在生成途中被打断，先挪到旁边。"""
    set_aside(dest)
    return clone_for_sample(evalset, dest)


def rerun_samples(
    evalset: Path,
    novel: str,
    keys: list[str],
    out: Path,
    llm: LLMClient,
    config: PipelineConfig,
    *,
    variant: str,
    repeat: int,
    prompt_dir: Path | None = None,
    judge_node: str = "judge",
) -> list[ResultRow]:
    """每个“样本 × 第几次”复制一份工作副本，用生产的 rerun 重新生成，再算指标、请评委。

    每次都用独立副本：几次重复互不干扰，调用统计也只含这一次的生成。
    副本已经由别的评委评过、或者生成已完成只差评委时不再生成，只请这个评委评同一份产物。
    返回这次新完成的结果行。
    """
    rows: list[ResultRow] = []
    tasks = plan_rerun(out, novel, keys, variant=variant, repeat=repeat, judge_node=judge_node)
    for task in tasks:
        ident = row_ident(out, novel, task.key, variant, task.repeat, judge_node)
        if task.previous is not None and not task.judge:
            row = _refused(ident, task.previous.reason or "")
        elif task.generate:
            row = _generate_and_judge(evalset, task, llm, config, ident, prompt_dir, len(rows))
        else:
            row = _judge_copy(RunStore(task.dest), task.key, llm, config, ident)
        append_row(out, row)
        rows.append(row)
    return rows


def _generate_and_judge(
    evalset: Path,
    task: RerunTask,
    llm: LLMClient,
    config: PipelineConfig,
    ident: dict,
    prompt_dir: Path | None,
    finished: int,
) -> ResultRow:
    store = _fresh_copy(evalset, task.dest)
    # 费用已在命令行统一报价确认过，这里每次都同意；force：冻结产物里的人工修改不算阻碍
    with prompt_override(prompt_dir) if prompt_dir else nullcontext():
        report = rerun(store, task.key, llm, config, approve_cost=lambda _: True, force=True)
    if not report.ran:
        _raise_if_interrupted(store, task.key, report.reason, finished)
        return _refused(ident, report.reason)
    return _judge_copy(store, task.key, llm, config, ident)


def _judge_copy(
    store: RunStore, key: str, llm: LLMClient, config: PipelineConfig, ident: dict
) -> ResultRow:
    """评委记录写进同一个副本：记录名带评委节点，不同评委之间、和生成记录之间都不冲突。"""
    stats = generation_stats(store, key, key)
    version = stats.calls.prompt_version if stats else None
    return judged_row(store, key, MeteredLLM(llm, store, config), config, ident, stats, version)


def _refused(ident: dict, reason: str) -> ResultRow:
    return ResultRow(
        **ident,
        status="refused",
        reason=reason,
        metrics={},
        scores={},
        calls=None,
        prompt_version=None,
        judge_cost=0.0,
    )


def _raise_if_interrupted(store: RunStore, key: str, reason: str, finished: int) -> None:
    """生成途中失败（网络故障、超过单次费用上限等）是临时问题，不能记成“无法运行”：
    记了就会被当作已完成，以后永远跳过。所以中断实验，等问题解决后重新运行同一命令。
    """
    state = store.state(key)
    failed = state.status == Status.FAILED and state.failure == reason
    if failed or reason == COST_DECLINED:
        raise ExperimentError(
            f"重新生成 {key} 失败：{reason}。这次已完成的 {finished} 行结果已保存，"
            "问题解决后重新运行同一命令，会从这里继续"
        )
