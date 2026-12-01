"""流水线里每个“单元”（一章的理解、设定库草稿、分集计划、一集的剧本、一集的分镜）怎么生成。

每个单元都记录“生成时实际读入内容的指纹”，之后用同样的方式重新计算，就能判断它是否过期。
"""

from dataclasses import dataclass

from pydantic import BaseModel

from novel2storyboard.pipeline.config import PipelineConfig
from novel2storyboard.pipeline.cost import MeteredLLM
from novel2storyboard.pipeline.episode_io import save_episode
from novel2storyboard.pipeline.gates import find_placeholders
from novel2storyboard.pipeline.nodes.n0_preprocess import Source
from novel2storyboard.pipeline.nodes.n1_understand import (
    ChapterUnderstanding,
    PlotPoint,
    PlotPointSnapshot,
    n1_input,
    run_n1,
)
from novel2storyboard.pipeline.nodes.n2_bible import n2_input, run_n2
from novel2storyboard.pipeline.nodes.n3_plan import EpisodePlan, n3_input, run_n3
from novel2storyboard.pipeline.nodes.n4_script import (
    N4Context,
    Script,
    check_script,
    max_line_chars,
    n4_input,
    run_n4,
)
from novel2storyboard.pipeline.nodes.n5_storyboard import N5Context, n5_input
from novel2storyboard.pipeline.nodes.n6_assemble import SCRIPT_FAILED_NOTE, fallback_episode, run_n5
from novel2storyboard.pipeline.repair import RepairOutcome
from novel2storyboard.pipeline.store import (
    BIBLE,
    BIBLE_DRAFT,
    PLAN,
    PLAN_DRAFT,
    POINTS,
    RunStore,
    Status,
    board_key,
    chapter_key,
    fingerprint,
    pristine_key,
    script_key,
)
from novel2storyboard.schema import StoryBible, format_issues


@dataclass
class Env:
    store: RunStore
    llm: MeteredLLM
    config: PipelineConfig
    source: Source


def stage1_keys(source: Source) -> list[str]:
    return [*(chapter_key(c.chapter) for c in source.chapters), BIBLE_DRAFT, PLAN_DRAFT]


def load_understandings(store: RunStore, source: Source) -> list[ChapterUnderstanding]:
    return [store.read(chapter_key(c.chapter), ChapterUnderstanding) for c in source.chapters]


@dataclass
class Stage2:
    """第二段要用的、已经确认过的上游内容。"""

    plan: EpisodePlan
    bible: StoryBible
    points: dict[str, PlotPoint]

    @classmethod
    def load(cls, store: RunStore) -> "Stage2":
        """只读审核点 1 确认时生成的正式文件，不读之后可能又被改动的草稿。"""
        snapshot = store.read(POINTS, PlotPointSnapshot)
        points = {p.plot_point_id: p for p in snapshot.plot_points}
        return cls(store.read(PLAN, EpisodePlan), store.read(BIBLE, StoryBible), points)

    def episode_ids(self) -> list[str]:
        return [e.episode_id for e in self.plan.episodes]

    def n4_context(self, config: PipelineConfig, episode_id: str) -> N4Context:
        ids = [e.episode_id for e in self.plan.episodes]
        index = ids.index(episode_id)
        return N4Context(
            outline=self.plan.episodes[index],
            previous=self.plan.episodes[index - 1] if index else None,
            plan=self.plan,
            bible=self.bible,
            max_line_chars=max_line_chars(config, self.bible),
            targets=config.targets,
            plot_points=self.points,
        )

    def n5_context(self, env_source: Source, config: PipelineConfig, script: Script) -> N5Context:
        return N5Context(
            script=script,
            outline=self.plan.episode(script.episode_id),
            plot_points=self.points,
            bible=self.bible,
            source=env_source,
            targets=config.targets,
        )


def n4_fingerprint(stage2: Stage2, source: Source, config: PipelineConfig, episode_id: str) -> str:
    return fingerprint(n4_input(stage2.n4_context(config, episode_id), stage2.points, source))


def n5_fingerprint(stage2: Stage2, source: Source, config: PipelineConfig, script: Script) -> str:
    return fingerprint(n5_input(stage2.n5_context(source, config, script)))


def record_summary(env: Env, key: str, outcome: RepairOutcome) -> None:
    """节点跑完后记一条小结：每次尝试有哪些问题、是否重试用尽。评测和排查都要用。"""
    env.store.record_call(
        key,
        {
            "kind": "summary",
            "cost": 0.0,
            "exhausted": outcome.exhausted,
            "attempts": [
                [{"code": i.code, "where": i.where, "message": i.message} for i in attempt.issues]
                for attempt in outcome.attempts
            ],
            "warnings": outcome.warnings,
        },
    )


def _write_draft(
    env: Env, key: str, artifact: BaseModel, stamp: str, outcome: RepairOutcome
) -> None:
    record_summary(env, key, outcome)
    env.store.write(
        key,
        artifact,
        input_fingerprint=stamp,
        status=Status.AWAITING_REVIEW,
        degraded=bool(getattr(artifact, "degraded", False)),
        warnings=outcome.warnings,
    )


class UnitError(Exception):
    """生成某个单元时遇到作者需要处理的问题（比如剧本被改坏了）。信息为中文。"""


def generate(env: Env, key: str) -> None:
    """生成一个单元并存盘。key 不认识时抛 ValueError。"""
    env.llm.unit = key
    store, source, config = env.store, env.source, env.config
    if key.startswith("n1/ch"):
        chapter = source.chapter(int(key.removeprefix("n1/ch")))
        earlier = [
            store.read(chapter_key(c.chapter), ChapterUnderstanding)
            for c in source.chapters
            if c.chapter < chapter.chapter
        ]
        # 姓名和别名都告诉模型，它才认得出“太太”就是前面出现过的“林晚”
        names = list(
            dict.fromkeys(
                n for u in earlier for m in u.character_mentions for n in (m.name, *m.aliases)
            )
        )
        understanding, outcome = run_n1(chapter, names, env.llm, config)
        _write_draft(env, key, understanding, fingerprint(n1_input(chapter, names)), outcome)
    elif key == BIBLE_DRAFT:
        understandings = load_understandings(store, source)
        draft, outcome = run_n2(understandings, source, env.llm, config)
        _write_draft(env, key, draft, fingerprint(n2_input(understandings)), outcome)
    elif key == PLAN_DRAFT:
        understandings = load_understandings(store, source)
        confirmed = (
            [e.episode_id for e in store.read(PLAN, EpisodePlan).episodes]
            if store.exists(PLAN)
            else []
        )
        plan, outcome = run_n3(understandings, source, env.llm, config, confirmed)
        points = [p for u in understandings for p in u.plot_points]
        stamp = fingerprint(n3_input(points, config.targets, source))
        _write_draft(env, key, plan, stamp, outcome)
    elif key.startswith("n4/"):
        _generate_script(env, key.removeprefix("n4/"))
    elif key.startswith("n5/") and not key.endswith(".pristine"):
        _generate_board(env, key.removeprefix("n5/"))
    else:
        raise ValueError(f"不认识的产物：{key}")


def _generate_script(env: Env, episode_id: str) -> None:
    stage2 = Stage2.load(env.store)
    ctx = stage2.n4_context(env.config, episode_id)
    script, outcome = run_n4(ctx, stage2.points, env.source, env.llm, env.config)
    key = script_key(episode_id)
    record_summary(env, key, outcome)
    env.store.write(
        key,
        script,
        input_fingerprint=fingerprint(n4_input(ctx, stage2.points, env.source)),
        degraded=script.degraded,
        warnings=outcome.warnings,
    )


def _generate_board(env: Env, episode_id: str) -> None:
    stage2 = Stage2.load(env.store)
    script = env.store.read(script_key(episode_id), Script)
    # 剧本可能被作者手改过：先检查，有问题就在调用模型之前拦下，免得白花钱
    problems = check_script(script, stage2.n4_context(env.config, episode_id)).issues
    if problems:
        raise UnitError(
            f"剧本 {script_key(episode_id)} 有问题，请先修改剧本，再重跑分镜：\n{format_issues(problems)}"
        )
    ctx = stage2.n5_context(env.source, env.config, script)
    key = board_key(episode_id)
    warnings: list[str] = []
    if find_placeholders(script.scenes):
        # 剧本里还有占位内容时不调用分镜模型，否则会在占位剧本上生成“看似正常”的镜头。
        # 只看内容、不看 degraded 标记：作者补写完剧本后，就能正常重跑分镜
        doc = fallback_episode(ctx, [SCRIPT_FAILED_NOTE])
    else:
        doc, outcome = run_n5(ctx, env.llm, env.config)
        record_summary(env, key, outcome)
        warnings = outcome.warnings
    stamp = fingerprint(n5_input(ctx))
    index = env.source.source_index()
    # 同时存一份不允许修改的原始输出，之后用来判断哪些镜头被人工改过
    for target, status in ((pristine_key(episode_id), Status.DONE), (key, Status.AWAITING_REVIEW)):
        rejected = save_episode(
            env.store,
            target,
            doc,
            stage2.bible,
            index,
            input_fingerprint=stamp,
            status=status,
            warnings=warnings,
        )
        if rejected:
            raise UnitError(f"生成的分镜没能通过校验，无法保存：\n{format_issues(rejected)}")
