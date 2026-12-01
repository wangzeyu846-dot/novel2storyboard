"""对照组（两步到位）的完整运行，以及两边共用的运行目录操作（评测设计文档第 6 节，实验 1）。

对照组是节点设计里的方案丙：理解、压缩、分集（含设定库）合成一次调用；剧本和分镜合成一次
调用（每集一次）。为了公平比较，对照组输出和拆节点一方相同的数据格式，用同一套检查（check_*）
和组装（assemble_*）程序，同样享有“反馈 → 重试”；合格后按生产的键写进运行目录，评委看到的
材料也就和拆节点一方完全相同。

唯一的不同在重试用尽时：保底产物是流水线自己的设计，对照组没有。这一步直接记为降级、不写
产物，原因写进这一步各产物的状态（failure），结果行据此记为 degraded。
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from novel2storyboard.eval.results import ExperimentError
from novel2storyboard.pipeline.config import EpisodeTargets, PipelineConfig
from novel2storyboard.pipeline.cost import MeteredLLM
from novel2storyboard.pipeline.episode_io import save_episode
from novel2storyboard.pipeline.gates import review1_is_current
from novel2storyboard.pipeline.llm import LLMClient
from novel2storyboard.pipeline.nodes.n0_preprocess import Source, preprocess
from novel2storyboard.pipeline.nodes.n1_understand import (
    ChapterUnderstanding,
    UnderstandingDraft,
    assemble_understanding,
    check_understanding,
)
from novel2storyboard.pipeline.nodes.n2_basis import verified
from novel2storyboard.pipeline.nodes.n2_bible import BibleReply, assemble_bible, check_bible
from novel2storyboard.pipeline.nodes.n3_plan import PlanReply, assemble_plan, check_plan
from novel2storyboard.pipeline.nodes.n4_script import (
    N4Context,
    Script,
    ScriptReply,
    assemble_script,
    check_script,
    n4_input,
)
from novel2storyboard.pipeline.nodes.n5_storyboard import N5Context, StoryboardReply
from novel2storyboard.pipeline.nodes.n6_assemble import assemble_episode, check_storyboard
from novel2storyboard.pipeline.repair import (
    CheckResult,
    NodeSpec,
    load_prompt,
    render_input,
    run_with_repair,
)
from novel2storyboard.pipeline.review import confirm_review1
from novel2storyboard.pipeline.store import (
    BIBLE_DRAFT,
    PLAN_DRAFT,
    SETTINGS,
    SOURCE,
    RunStore,
    Status,
    board_key,
    chapter_key,
    fingerprint,
    script_key,
)
from novel2storyboard.pipeline.units import (
    Env,
    Stage2,
    n4_fingerprint,
    n5_fingerprint,
    record_summary,  # 调用记录的小结格式和流水线保持一致，评测才能用同一套统计
    stage1_keys,
)
from novel2storyboard.schema import ProjectSettings
from novel2storyboard.schema.common import StrictModel, ValidationIssue

PIPELINE, BASELINE = "pipeline", "baseline"  # 结果行的 variant
PLAN_STEP, EPISODE_STEP = "baseline_plan", "baseline_episode"  # 配置里的节点名，也是调用记录名


class BaselinePlanReply(StrictModel):
    chapters: list[UnderstandingDraft]
    bible: BibleReply
    plan: PlanReply


class BaselineEpisodeReply(StrictModel):
    script: ScriptReply
    storyboard: StoryboardReply


@dataclass
class PlanContext:
    source: Source
    targets: EpisodeTargets


@dataclass
class EpisodeContext:
    episode_id: str
    stage2: Stage2
    source: Source
    config: PipelineConfig

    def n4(self) -> N4Context:
        return self.stage2.n4_context(self.config, self.episode_id)

    def n5(self, script: Script) -> N5Context:
        return self.stage2.n5_context(self.source, self.config, script)


def _absorb(result: CheckResult, part: CheckResult, label: str) -> None:
    """并入一部分的检查结果。位置前加上这部分在回复里的字段名，模型才知道错在哪一部分。"""
    for issue in part.issues:
        where = f"{label}.{issue.where}" if issue.where else label
        result.issues.append(ValidationIssue(issue.code, where, issue.message))
    result.warnings += [f"{label}：{warning}" for warning in part.warnings]


def _understandings(reply: BaselinePlanReply, source: Source) -> list[ChapterUnderstanding]:
    pairs = zip(reply.chapters, source.chapters, strict=True)
    return [assemble_understanding(draft, chapter) for draft, chapter in pairs]


def check_baseline_plan(reply: BaselinePlanReply, ctx: PlanContext) -> CheckResult:
    """章节数对上后逐章检查；情节点都合格了，再按程序分配的编号检查设定库和分集计划。"""
    result = CheckResult()
    chapters = ctx.source.chapters
    if len(reply.chapters) != len(chapters):
        message = (
            f"原文共 {len(chapters)} 章，chapters 要按顺序每章一项，现在是 {len(reply.chapters)} 项"
        )
        result.issues.append(ValidationIssue("chapter_count", "chapters", message))
        return result
    for index, (draft, chapter) in enumerate(zip(reply.chapters, chapters, strict=True)):
        _absorb(result, check_understanding(draft, chapter), f"chapters[{index}]")
    if result.issues:
        # 情节点还不合格时，设定库和分集计划的检查只会多出一串连带的问题
        return result
    understandings = _understandings(reply, ctx.source)
    points = [point for u in understandings for point in u.plot_points]
    _absorb(result, check_bible(reply.bible, understandings), "bible")
    _absorb(result, check_plan(reply.plan, points, ctx.source, ctx.targets), "plan")
    return result


def check_baseline_episode(reply: BaselineEpisodeReply, ctx: EpisodeContext) -> CheckResult:
    """先查剧本；剧本合格后按编号规则组装出剧本行编号，再查分镜的引用关系和分镜本身。"""
    result = CheckResult()
    _absorb(result, check_script(reply.script, ctx.n4()), "script")
    if result.issues:
        return result  # 剧本不合格时，分镜引用的剧本行本身就靠不住
    script = assemble_script(reply.script, ctx.episode_id)
    _absorb(result, check_storyboard(reply.storyboard, ctx.n5(script)), "storyboard")
    return result


PLAN_SPEC = NodeSpec(name=PLAN_STEP, draft_model=BaselinePlanReply, check=check_baseline_plan)
EPISODE_SPEC = NodeSpec(
    name=EPISODE_STEP, draft_model=BaselineEpisodeReply, check=check_baseline_episode
)


def baseline_plan_input(source: Source, targets: EpisodeTargets) -> dict[str, Any]:
    """第一步读入全书原文。每段附上字数：拆节点一方的 N3 拿到的是程序算好的每个情节点的
    原文字数，对照组还没有情节点，给到段落一级，分集时才有同样的依据。"""
    return {
        "chapters": [
            {
                "chapter": chapter.chapter,
                "title": chapter.title,
                "paragraphs": [
                    {**p.model_dump(), "chars": len(p.text)} for p in chapter.paragraphs
                ],
            }
            for chapter in source.chapters
        ],
        "targets": targets.model_dump(mode="json"),
    }


def baseline_episode_input(ctx: EpisodeContext) -> dict[str, Any]:
    """第二步读入 N4 的全部输入，再加上 N5 要用、N4 没有的：服饰变体、画幅和单镜头时长上限、
    镜头数目标。不给剧本，剧本由这一步自己写。"""
    data = n4_input(ctx.n4(), ctx.stage2.points, ctx.source)
    bible = ctx.stage2.bible
    outfits = {c.character_id: [o.model_dump() for o in c.outfits] for c in bible.characters}
    for character in data["characters"]:
        character["outfits"] = outfits[character["character_id"]]
    data["targets"]["shots"] = list(ctx.config.targets.shots)
    settings = {
        "aspect_ratio": bible.settings.aspect_ratio.value,
        "max_shot_duration_sec": bible.settings.max_shot_duration_sec,
    }
    return {"episode_id": ctx.episode_id, **data, "settings": settings}


def new_run(source_file: Path, out: Path) -> RunStore:
    """和 n2s new 一样：切章切段，写入原文和默认的项目设置。"""
    store = RunStore(out)
    if store.exists(SOURCE):
        raise ExperimentError(f"运行目录 {out} 里已经有一个作品，请换一个目录")
    source = preprocess(source_file.read_text(encoding="utf-8"))
    store.write(SOURCE, source, input_fingerprint="")
    store.write(SETTINGS, ProjectSettings(), input_fingerprint="")
    return store


def episode_ids(store: RunStore, episodes: int) -> list[str]:
    """前 episodes 集的编号。没有有效的分集计划（第一步降级、审核点 1 没通过）时按 E01 起编号：
    这几集的产物都缺失，也要各出一行降级的结果，否则降级率会被低估。"""
    if review1_is_current(store):
        return Stage2.load(store).episode_ids()[:episodes]
    return [f"E{number:02d}" for number in range(1, episodes + 1)]


def episode_keys(ids: list[str]) -> list[str]:
    return [key for episode_id in ids for key in (script_key(episode_id), board_key(episode_id))]


def confirm_or_mark(store: RunStore, source: Source, config: PipelineConfig, episodes: int) -> bool:
    """审核点 1 不做人工修改，直接确认。没通过时剧本和分镜无从生成，记下原因。"""
    result = confirm_review1(store, source, config)
    if not result.ok:
        problems = "；".join(f"{i.where}：{i.message}" for i in result.issues[:5])
        reason = f"审核点 1 没能自动确认，剧本和分镜无法生成。问题：{problems}"
        for key in episode_keys(episode_ids(store, episodes)):
            store.set_status(key, Status.FAILED, failure=reason)
    return result.ok


def _step[D: StrictModel, C](
    env: Env, unit: str, spec: NodeSpec[D, C], ctx: C, data: dict, keys: list[str], label: str
) -> D | None:
    """调用一次对照组的模型（含反馈重试）。重试用尽时把这一步的产物记为失败、写明原因，返回 None。"""
    env.llm.unit = unit
    _, system_prompt = load_prompt(spec.name)
    outcome = run_with_repair(spec, ctx, system_prompt, render_input(data), env.llm, env.config)
    record_summary(env, unit, outcome)
    if outcome.draft is None:
        problems = "；".join(issue.message for issue in outcome.last_issues[:5])
        reason = (
            f"对照组{label}连续 {len(outcome.attempts)} 次输出不合格，按规则记为降级，"
            f"不写产物。最后一次的问题：{problems}"
        )
        for key in keys:
            env.store.set_status(key, Status.FAILED, failure=reason)
    return outcome.draft


def _run_episode(env: Env, stage2: Stage2, episode_id: str) -> None:
    ctx = EpisodeContext(episode_id, stage2, env.source, env.config)
    keys = episode_keys([episode_id])
    label = f"第二步（{episode_id} 的剧本和分镜合成一次调用）"
    unit = f"{EPISODE_STEP}/{episode_id}"
    reply = _step(env, unit, EPISODE_SPEC, ctx, baseline_episode_input(ctx), keys, label)
    if reply is None:
        return
    script = assemble_script(reply.script, episode_id)
    # 输入指纹按拆节点一方的算法记：两边的产物在流水线看来同样“没有过期”
    stamp = n4_fingerprint(stage2, env.source, env.config, episode_id)
    env.store.write(script_key(episode_id), script, input_fingerprint=stamp)
    rejected = save_episode(
        env.store,
        board_key(episode_id),
        assemble_episode(reply.storyboard, ctx.n5(script)),
        stage2.bible,
        env.source.source_index(),
        input_fingerprint=n5_fingerprint(stage2, env.source, env.config, script),
        status=Status.AWAITING_REVIEW,
    )
    if rejected:  # 检查已经通过，保存时又被拒绝只可能是程序缺陷，不能悄悄当作降级
        problems = "；".join(issue.message for issue in rejected[:5])
        raise ExperimentError(f"对照组的 {board_key(episode_id)} 通过了检查却没能保存：{problems}")


def run_baseline(
    source_file: Path, out: Path, llm: LLMClient, config: PipelineConfig, episodes: int = 3
) -> RunStore:
    """对照组：第一步合格后写进运行目录、确认审核点 1，再逐集跑第二步，只跑前 episodes 集。"""
    store = new_run(source_file, out)
    source = store.read(SOURCE, Source)
    env = Env(store, MeteredLLM(llm, store, config), config, source)
    data = baseline_plan_input(source, config.targets)
    keys = [*stage1_keys(source), *episode_keys(episode_ids(store, episodes))]
    label = "第一步（理解、设定库、分集合成一次调用）"
    ctx = PlanContext(source, config.targets)
    reply = _step(env, PLAN_STEP, PLAN_SPEC, ctx, data, keys, label)
    if reply is None:
        return store
    # 按生产的键写成审核点 1 的草稿，和拆节点一方第一段跑完时一样
    stamp, waiting = fingerprint(data), Status.AWAITING_REVIEW
    for understanding in (understandings := _understandings(reply, source)):
        key = chapter_key(understanding.chapter)
        store.write(key, understanding, input_fingerprint=stamp, status=waiting)
    bible = verified(reply.bible, understandings, source)  # 依据由程序核对，两组同口径（ADR-027）
    store.write(BIBLE_DRAFT, assemble_bible(bible), input_fingerprint=stamp, status=waiting)
    store.write(PLAN_DRAFT, assemble_plan(reply.plan), input_fingerprint=stamp, status=waiting)
    if not confirm_or_mark(store, source, config, episodes):
        return store
    stage2 = Stage2.load(store)
    for episode_id in stage2.episode_ids()[:episodes]:
        _run_episode(env, stage2, episode_id)
    return store
