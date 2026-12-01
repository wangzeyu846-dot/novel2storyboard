"""流水线的编排：按顺序生成各个单元，在审核点停下；重跑；确认仍然有效（设计文档 7.4、7.6）。"""

from collections.abc import Callable
from dataclasses import dataclass, field

from novel2storyboard.pipeline.config import PipelineConfig
from novel2storyboard.pipeline.cost import (
    BudgetExceeded,
    CostEstimate,
    MeteredLLM,
    estimate_cost,
    estimate_unit_cost,
)
from novel2storyboard.pipeline.cost_models import CostScope
from novel2storyboard.pipeline.episode_io import load_episode
from novel2storyboard.pipeline.gates import reopen_edited_boards, review1_is_current
from novel2storyboard.pipeline.line_refs import check_line_refs
from novel2storyboard.pipeline.llm import LLMClient, LLMError
from novel2storyboard.pipeline.nodes.n0_preprocess import Source
from novel2storyboard.pipeline.nodes.n4_script import Script, check_script
from novel2storyboard.pipeline.review import (
    REVIEW1_STALE,
    ReviewResult,
    deleted_shots,
    dialogue_warnings,
    mark_human_edits,
)
from novel2storyboard.pipeline.staleness import refresh_staleness, stale_units
from novel2storyboard.pipeline.store import (
    BIBLE_DRAFT,
    PLAN,
    PLAN_DRAFT,
    SOURCE,
    ArtifactError,
    RunStore,
    Status,
    board_key,
    pristine_key,
    script_key,
)
from novel2storyboard.pipeline.units import (
    Env,
    Stage2,
    UnitError,
    generate,
    n4_fingerprint,
    n5_fingerprint,
    stage1_keys,
)
from novel2storyboard.schema import validate_episode
from novel2storyboard.schema.common import ValidationIssue

__all__ = [
    "Progress",
    "RunReport",
    "human_changes",
    "keep_as_valid",
    "refresh_staleness",
    "rerun",
    "run",
]

REVIEW1_NOTE = "第一段已完成：请审核各章的情节点、设定库草稿和分集计划，然后确认审核点 1"
REVIEW2_NOTE = "分镜已生成：请逐集审核，然后确认各集的审核点 2"
COST_DECLINED = "没有确认费用估算，未调用模型"
Approve = Callable[[CostEstimate], bool]
# 参数：产物键、"start" 或 "done"。界面用它显示“正在生成 xxx”；命令行不传
Progress = Callable[[str, str], None]


class _Cancelled(Exception):
    """到达下一个产物的生成边界时，执行用户的停止请求。"""


@dataclass
class RunReport:
    stopped_at: str  # "cost" / "review1" / "review2" / "done" / "cancelled"，或者产物键
    reason: str
    ran: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    stale: list[tuple[str, str]] = field(default_factory=list)  # (产物键, 过期原因)


def _generate_reporting(
    env: Env,
    key: str,
    report: RunReport,
    on_progress: Progress | None,
    should_cancel: Callable[[], bool] | None,
) -> None:
    """在开工前检查停止请求，等产物落盘并更新报告后才通知完成。"""
    if should_cancel is not None and should_cancel():
        raise _Cancelled("已在下一个产物开始前停止")
    if on_progress:
        on_progress(key, "start")
    from novel2storyboard.observations.generation import observe_generation

    with observe_generation(key):
        generate(env, key)
    report.ran.append(key)
    if on_progress:
        on_progress(key, "done")


def _usable(store: RunStore, key: str) -> bool:
    return store.exists(key) and store.state(key).status != Status.FAILED


def run(
    store: RunStore,
    llm: LLMClient,
    config: PipelineConfig,
    *,
    approve_cost: Approve,
    on_progress: Progress | None = None,
    estimate_scope: CostScope = "remaining",
    should_cancel: Callable[[], bool] | None = None,
) -> RunReport:
    """从当前位置往下跑，到下一个审核点或出错处停下。

    已经存在的产物一律跳过，即使它已过期：重跑要花钱，还可能覆盖人工修改，必须由作者决定。
    但过期的产物会在报告里逐个列出，而且只要还有过期的，就不会报告“全部完成”。
    """
    source = store.read(SOURCE, Source)
    reopened = reopen_edited_boards(store)
    refresh_staleness(store, source, config)
    estimate = estimate_cost(source, store, config, scope=estimate_scope)
    if estimate.calls and not approve_cost(estimate):
        return RunReport("cost", COST_DECLINED)

    env = Env(store, MeteredLLM(llm, store, config), config, source)
    report = RunReport("", "")
    current = ""

    def ensure(key: str) -> None:
        nonlocal current
        current = key
        if _usable(store, key):
            report.skipped.append(key)
        else:
            _generate_reporting(env, key, report, on_progress, should_cancel)

    try:
        for key in stage1_keys(source):
            ensure(key)
        if not review1_is_current(store):
            report.stopped_at = "review1"
            report.reason = REVIEW1_STALE if store.exists(PLAN) else REVIEW1_NOTE
            return report
        episode_ids = Stage2.load(store).episode_ids()
        for episode_id in episode_ids:
            ensure(script_key(episode_id))
            ensure(board_key(episode_id))
    except _Cancelled as exc:
        report.stopped_at, report.reason = "cancelled", str(exc)
        return report
    except (LLMError, BudgetExceeded, UnitError) as exc:
        store.set_status(current, Status.FAILED, failure=str(exc))
        report.stopped_at, report.reason = current, str(exc)
        return report

    report.stale = stale_units(store)
    approved = all(store.state(board_key(e)).status == Status.APPROVED for e in episode_ids)
    notes = []
    if reopened:
        notes.append(f"这些分镜在确认之后又被改过，已退回“等待审核”：{'、'.join(reopened)}")
    if report.stale:
        listed = "；".join(f"{key}（{reason}）" for key, reason in report.stale)
        notes.append(
            f"以下产物已过期：{listed}。请对每一个执行 rerun（重新生成）或 keep（确认仍然有效）"
        )
    if approved and not report.stale:
        report.stopped_at, report.reason = "done", "全部剧集都已审核通过"
    else:
        report.stopped_at = "review2"
        report.reason = "\n".join([*notes, REVIEW2_NOTE])
    return report


def human_changes(store: RunStore, key: str) -> list[str]:
    """这个产物里有哪些人工修改（重跑会把它们覆盖掉）。"""
    if not store.exists(key):
        return []
    if key.startswith("n5/"):
        episode_id = key.removeprefix("n5/")
        try:
            current = load_episode(store, key)
            pristine = load_episode(store, pristine_key(episode_id))
            marked = mark_human_edits(current, pristine)
        except ArtifactError:
            return [f"{key}（文件被改动过，且已无法读取）"]
        edited = [
            shot.shot_id
            for scene in marked.episode.scenes
            for shot in scene.shots
            if shot.edited_by_human
        ]
        return edited + [f"{shot_id}（已删除）" for shot_id in deleted_shots(current, pristine)]
    return [key] if store.is_modified(key) else []


def _rerun_refusal(store: RunStore, source: Source, key: str) -> str | None:
    """不能重跑时返回原因：产物名不认识，或者第二段的前提（审核点 1 有效）不满足。"""
    if key in stage1_keys(source):
        return None
    if not key.startswith(("n4/", "n5/")) or key.endswith(".pristine"):
        return f"不认识的产物：{key}。可以重跑的有 n1/chNN、n2/bible_draft、n3/plan_draft、n4/ENN、n5/ENN"
    if not review1_is_current(store):
        return f"没有重跑：{REVIEW1_STALE}"
    episode_ids = Stage2.load(store).episode_ids()
    if key.split("/")[1] not in episode_ids:
        return f"不认识的产物：{key}。已确认的分集计划里只有 {'、'.join(episode_ids)}"
    return None


def rerun(
    store: RunStore,
    key: str,
    llm: LLMClient,
    config: PipelineConfig,
    *,
    approve_cost: Approve,
    force: bool = False,
    on_progress: Progress | None = None,
    should_cancel: Callable[[], bool] | None = None,
) -> RunReport:
    """重新生成一个产物。先估算费用并等确认；里面有人工修改时，必须加 force 才会覆盖。"""
    source = store.read(SOURCE, Source)
    refusal = _rerun_refusal(store, source, key)
    if refusal:
        return RunReport(key, refusal)
    changes = human_changes(store, key)
    if changes and not force:
        reason = f"没有重跑：{key} 里有人工修改（{'、'.join(changes)}），重跑会覆盖它们。确定要覆盖请加上强制选项"
        return RunReport(key, reason)
    if not approve_cost(estimate_unit_cost(source, config, key, store)):
        return RunReport(key, COST_DECLINED)
    env = Env(store, MeteredLLM(llm, store, config), config, source)
    report = RunReport(key, "")
    try:
        _generate_reporting(env, key, report, on_progress, should_cancel)
    except _Cancelled as exc:
        return RunReport("cancelled", str(exc))
    except ArtifactError as exc:
        return RunReport(key, f"无法重跑：它依赖的上游产物有问题。{exc}")
    except (LLMError, BudgetExceeded, UnitError) as exc:
        store.set_status(key, Status.FAILED, failure=str(exc))
        return RunReport(key, str(exc))
    report.reason = "已重新生成" + _follow_up_hint(key)
    return report


def _follow_up_hint(key: str) -> str:
    """第一段的草稿之间不做过期标记，重跑一章后要提醒作者处理下游草稿（devlog #24）。"""
    if not key.startswith("n1/"):
        return ""
    return (
        f"。注意：设定库草稿（{BIBLE_DRAFT}）和分集计划（{PLAN_DRAFT}）是按这一章的旧结果生成的，"
        "可能对不上新的人物、地点和情节点。确认审核点 1 之前，请检查并修改它们，"
        f"或者用 rerun {BIBLE_DRAFT}、rerun {PLAN_DRAFT} 重新生成"
    )


def keep_as_valid(
    store: RunStore, key: str, source: Source, config: PipelineConfig
) -> ReviewResult:
    """“确认仍然有效”：对过期的剧本或分镜重新做一遍检查，通过后清除过期标记，内容不变。"""
    if not key.startswith(("n4/", "n5/")) or key.endswith(".pristine"):
        message = "只有剧本（n4/…）和分镜（n5/…）可以“确认仍然有效”"
        return ReviewResult(False, [ValidationIssue("unsupported", key, message)])
    if not review1_is_current(store):
        return ReviewResult(False, [ValidationIssue("review1_not_current", key, REVIEW1_STALE)])
    episode_id = key.split("/")[1]
    warnings: list[str] = []
    try:
        stage2 = Stage2.load(store)
        if episode_id not in stage2.episode_ids():
            message = "这一集已经不在分集计划里，无法确认仍然有效"
            return ReviewResult(False, [ValidationIssue("removed", key, message)])
        script = store.read(script_key(episode_id), Script)
        if key.startswith("n4/"):
            issues = check_script(script, stage2.n4_context(config, episode_id)).issues
            stamp = n4_fingerprint(stage2, source, config, episode_id)
        else:
            doc = load_episode(store, key)
            issues = validate_episode(doc, stage2.bible, source.source_index())
            if not issues:
                issues = check_line_refs(doc, script)
            stamp = n5_fingerprint(stage2, source, config, script)
            warnings = dialogue_warnings(store, episode_id, doc)
    except ArtifactError as exc:
        return ReviewResult(
            False, exc.issues or [ValidationIssue("missing_artifact", key, str(exc))]
        )
    if issues:
        return ReviewResult(False, issues, warnings)
    store.set_input_fingerprint(key, stamp)
    store.clear_stale(key)
    return ReviewResult(True, [], warnings)
