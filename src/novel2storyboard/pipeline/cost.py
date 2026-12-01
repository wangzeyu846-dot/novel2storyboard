"""费用：运行前估算最多会花多少钱；运行中逐次记录，超过上限立即停下（设计文档 7.5）。"""

import math
from decimal import Decimal

from novel2storyboard.observations.network import response_recorded
from novel2storyboard.pipeline.config import PipelineConfig
from novel2storyboard.pipeline.cost_models import CostEstimate, CostLine, CostScope
from novel2storyboard.pipeline.gates import review1_is_current
from novel2storyboard.pipeline.llm import LLMClient, LLMResponse, Messages, cost_of
from novel2storyboard.pipeline.nodes.n0_preprocess import Source
from novel2storyboard.pipeline.nodes.n1_understand import PlotPointSnapshot
from novel2storyboard.pipeline.nodes.n3_plan import EpisodePlan
from novel2storyboard.pipeline.repair import PROMPTS_DIR, load_prompt
from novel2storyboard.pipeline.store import (
    BIBLE_DRAFT,
    PLAN,
    PLAN_DRAFT,
    POINTS,
    RunStore,
    Status,
    board_key,
    chapter_key,
    script_key,
)

# 估算用的假设，按两次真实试跑校准（ADR-013、ADR-014，devlog #19、#21），
# 由 tests/pipeline/test_cost.py 用实测用量检查：不低于实测，也不超过实测的 2.5 倍。
# 发给模型的内容按“字符数 × 0.6”换算成 token。
TOKENS_PER_CHAR = 0.6
# 不知道一集对应多少原文时的兜底值，等于默认目标 500～800 字的中间值（ADR-017）。
# 正常情况下调用方会按配置里的目标传入
_DEFAULT_EPISODE_CHARS = 650
_FEEDBACK_TOKENS = 600  # 重试时附带的问题说明
_NODE_NAMES = {
    "n1": "章节理解",
    "n2": "设定库合并",
    "n3": "剧情压缩与分集",
    "n4": "剧本化",
    "n5": "分镜拆解",
}


class BudgetExceeded(Exception):
    """本次运行累计估算费用已达上限，无法继续调用。"""


def _has_prompt(node: str) -> bool:
    return (PROMPTS_DIR / f"{node}.md").exists()


class MeteredLLM:
    """记录每次响应的费用，达到本次运行上限后阻止后续调用。"""

    def __init__(self, inner: LLMClient, store: RunStore, config: PipelineConfig):
        self._inner = inner
        self._store = store
        self._config = config
        # 按本次落盘金额累计，避免历史总额相减或二进制累加影响等于上限时的判断。
        self._spent = Decimal(0)
        self._limit = Decimal(str(config.max_cost_per_run))
        self.unit = ""  # 当前正在生成的产物，由运行器设置

    def complete(self, node: str, messages: Messages) -> LLMResponse:
        limit = self._config.max_cost_per_run
        if self._spent >= self._limit:
            raise BudgetExceeded(
                f"这次运行的累计估算费用约 {self._spent:.2f} 元，已达到单次运行的费用上限 {limit:g} 元，已停止"
            )
        response = self._inner.complete(node, messages)
        spec = self._config.model_for(node)
        cost = cost_of(response, spec)
        legacy_call = self._store.record_call(
            self.unit,
            {
                "kind": "call",
                "node": node,
                # 没有 Prompt 文件的评测节点（比如交叉评委 judge_cross），版本记为空
                "prompt_version": load_prompt(node)[0] if _has_prompt(node) else None,
                "messages": messages,
                "reply": response.text,
                "model": response.model,
                "input_tokens": response.input_tokens,
                "output_tokens": response.output_tokens,
                "seconds": response.seconds,
                "cost": cost,
            },
        )
        self._spent += Decimal(str(cost))
        response_recorded(response, spec, legacy_call, cost)
        if self._spent > self._limit:
            raise BudgetExceeded(
                f"这次运行的累计估算费用约 {self._spent:.2f} 元，超过了单次运行的费用上限 {limit:g} 元，已停止"
            )
        return response


Unit = tuple[str, int, int]  # (节点, 一次调用的输入 tokens, 输出 tokens)


def estimate_unit(
    node: str, source: Source, chapter: int | None = None, episode_chars: int | None = None
) -> Unit:
    return (
        node,
        _input_tokens(node, source, chapter, episode_chars),
        _output_tokens(node, source, chapter, episode_chars),
    )


def expected_cost(
    config: PipelineConfig, node: str, input_tokens: int, output_tokens: int
) -> float:
    """一次通过、不重试时的费用。"""
    spec = config.model_for(node)
    return (input_tokens * spec.input_price + output_tokens * spec.output_price) / 1_000_000


def worst_cost(config: PipelineConfig, node: str, input_tokens: int, output_tokens: int) -> float:
    spec = config.model_for(node)
    total = 0.0
    for retry in range(config.max_repair_retries + 1):
        # 每次重试都要把上一次的输出和问题说明再发一遍
        resent = retry * (output_tokens + _FEEDBACK_TOKENS)
        total += (input_tokens + resent) * spec.input_price + output_tokens * spec.output_price
    return total / 1_000_000


def _input_tokens(
    node: str, source: Source, chapter: int | None = None, episode_chars: int | None = None
) -> int:
    """估算一次调用的输入量：Prompt 加上节点读入的内容，按字符数换算成 token。"""
    prompt = len(load_prompt(node)[1])
    total = _total_chars(source)
    if node == "n1":
        # 原文按段落包成 JSON，还附带前面章节的人物名单，所以按章节字数的 2 倍计
        chars = 2 * _chapter_chars(source, chapter) + 500
    elif node == "n2":
        chars = 0.6 * total + 600  # 各章的人物、地点线索，随全书篇幅增长
    elif node == "n3":
        chars = 0.6 * total + 1500  # 全部情节点的摘要，随全书篇幅增长
    elif node == "n4":
        # 这一集的情节点和对应原文、角色和场景列表、上一集的梗概（devlog #26）
        chars = 2.5 * _episode_chars(episode_chars) + 3000
    else:
        # 这一集的剧本、角色卡和场景卡
        chars = 1.7 * _episode_chars(episode_chars) + 3900
    return math.ceil((prompt + chars) * TOKENS_PER_CHAR)


def _output_tokens(
    node: str, source: Source, chapter: int | None = None, episode_chars: int | None = None
) -> int:
    """估算一次调用的输出量。都会随原文篇幅增长，不能用固定值（devlog #21、#26）。"""
    if node == "n1":
        return math.ceil(500 + 0.65 * _chapter_chars(source, chapter))
    if node == "n2":
        return math.ceil(600 + 0.2 * _total_chars(source))  # 角色卡、场景卡
    if node == "n3":
        return math.ceil(1000 + 0.25 * _total_chars(source))  # 每个情节点的去留和分集
    if node == "n4":
        return math.ceil(1500 + 1.3 * _episode_chars(episode_chars))  # 剧本
    return math.ceil(5000 + 2.5 * _episode_chars(episode_chars))  # 分镜，镜头多、字段多


def middle_episode_chars(config: PipelineConfig) -> int:
    """审核点 1 之前还不知道每集对应多少原文，按一集目标字数的中间值估算。"""
    return round(sum(config.targets.source_chars) / 2)


def _episode_chars(episode_chars: int | None) -> int:
    return _DEFAULT_EPISODE_CHARS if episode_chars is None else episode_chars


def _total_chars(source: Source) -> int:
    return sum(c.char_count() for c in source.chapters)


def _chapter_chars(source: Source, chapter: int | None) -> int:
    if chapter is not None:
        return source.chapter(chapter).char_count()
    return max(c.char_count() for c in source.chapters)  # 不知道是哪一章时按最长的一章算


def _summarize(units: list[Unit], config: PipelineConfig, note: str = "") -> CostEstimate:
    attempts = config.max_repair_retries + 1
    lines = []
    breakdown = []
    for node, name in _NODE_NAMES.items():
        mine = [unit for unit in units if unit[0] == node]
        if mine:
            count = len(mine)
            cost = sum(worst_cost(config, *unit) for unit in mine)
            breakdown.append(
                CostLine(
                    node,
                    name,
                    config.model_for(node).name,
                    count,
                    count * attempts,
                    sum(expected_cost(config, *unit) for unit in mine),
                    cost,
                )
            )
            lines.append(
                f"  {name}：{count} 次，使用 {config.model_for(node).name}，最多约 {cost:.2f} 元"
            )
    max_cost = sum(worst_cost(config, *unit) for unit in units)
    header = (
        f"还需要调用模型 {len(units)} 次{note}；如果每次都重试到上限，最多 {len(units) * attempts} 次，"
        f"最多花费约 {max_cost:.2f} 元（粗略估算，单次运行上限 {config.max_cost_per_run:g} 元）。"
    )
    expected = sum(expected_cost(config, *unit) for unit in units)
    detail = "\n".join([header, *lines])
    return CostEstimate(len(units), len(units) * attempts, max_cost, detail, expected, breakdown)


def estimate_cost(
    source: Source, store: RunStore, config: PipelineConfig, *, scope: CostScope = "remaining"
) -> CostEstimate:
    """估算剩余流程或到下一个审核点的费用；默认保留命令行和评测口径。"""
    if scope not in ("remaining", "next_gate"):
        raise ValueError("不支持的报价范围")

    def pending(key: str) -> bool:
        return not store.exists(key) or store.state(key).status == Status.FAILED

    units = [
        estimate_unit("n1", source, c.chapter)
        for c in source.chapters
        if pending(chapter_key(c.chapter))
    ]
    if pending(BIBLE_DRAFT):
        units.append(estimate_unit("n2", source))
    if pending(PLAN_DRAFT):
        units.append(estimate_unit("n3", source))

    note = ""
    if review1_is_current(store):
        chars = _episode_source_chars(store, source)
        units += [
            estimate_unit("n4", source, episode_chars=c)
            for e, c in chars.items()
            if pending(script_key(e))
        ]
        units += [
            estimate_unit("n5", source, episode_chars=c)
            for e, c in chars.items()
            if pending(board_key(e))
        ]
        return _summarize(units, config, note)
    if scope == "next_gate":
        return _summarize(units, config)
    middle = middle_episode_chars(config)
    if units:
        # 第一段还没跑完：按原文字数估计会分成几集，把第二段也算进来
        scripts = boards = max(1, math.ceil(_total_chars(source) / middle))
        note = f"（分集还没有确认，按原文字数估计约 {scripts} 集）"
    else:
        scripts = boards = 0  # 第一段已跑完、在等审核点 1：这次运行不会调用模型
    units += [estimate_unit("n4", source, episode_chars=middle)] * scripts
    units += [estimate_unit("n5", source, episode_chars=middle)] * boards
    return _summarize(units, config, note)


def estimate_unit_cost(
    source: Source, config: PipelineConfig, key: str, store: RunStore | None = None
) -> CostEstimate:
    """估算重新生成某一个产物最多要花多少钱。剧本和分镜要传 store，才能按这一集的原文字数算。"""
    node, _, name = key.partition("/")
    chapter = int(name.removeprefix("ch")) if node == "n1" else None
    episode_chars = middle_episode_chars(config)
    if node in ("n4", "n5") and store is not None and review1_is_current(store):
        episode_chars = _episode_source_chars(store, source).get(name, episode_chars)
    return _summarize([estimate_unit(node, source, chapter, episode_chars)], config)


def _episode_source_chars(store: RunStore, source: Source) -> dict[str, int]:
    """审核点 1 确认后，每一集保留的情节点对应多少字原文。"""
    points = {p.plot_point_id: p for p in store.read(POINTS, PlotPointSnapshot).plot_points}
    return {
        episode.episode_id: sum(
            source.char_count(points[i].chapter, *points[i].paragraphs)
            for i in episode.plot_point_ids
        )
        for episode in store.read(PLAN, EpisodePlan).episodes
    }
