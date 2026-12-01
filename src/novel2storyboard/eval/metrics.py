"""程序指标：免费、确定的数字（设计文档 7.2）。

两类：产物最近一次生成的调用统计（call_stats），以及各节点产物本身的质量指标（node_metrics）。
所有比例都是 0～1 的小数；“达标”类指标取 0 或 1（一集一个产物，只有达标与否）。
"""

from novel2storyboard.eval.calls import CALLS_DIR, latest_generation, read_call_records
from novel2storyboard.pipeline.config import EpisodeTargets, PipelineConfig
from novel2storyboard.pipeline.nodes.n0_preprocess import Source
from novel2storyboard.pipeline.nodes.n1_understand import ChapterUnderstanding, Importance
from novel2storyboard.pipeline.nodes.n2_bible import Basis, BibleDraft
from novel2storyboard.pipeline.nodes.n3_plan import DecisionKind, EpisodePlan
from novel2storyboard.pipeline.nodes.n4_script import LineType, Script
from novel2storyboard.pipeline.store import RunStore
from novel2storyboard.schema import EpisodeDocument, count_speech_chars
from novel2storyboard.schema.common import StrictModel


class CallStats(StrictModel):
    attempts: int  # 这次生成的调用条数（含修复重试）
    exhausted: bool  # 重试用尽仍不合格（走了降级）
    cost: float
    input_tokens: int
    output_tokens: int
    seconds: float
    prompt_version: int | None  # 最后一次调用用的 Prompt 版本；评测节点没有 Prompt 时为空


def call_stats(store: RunStore, key: str) -> CallStats | None:
    """只统计这个产物最近一次生成的调用；没有任何调用记录（比如冻结目录）时返回 None。"""
    records = read_call_records(store.root / CALLS_DIR).get(key)
    if not records:
        return None
    calls, summary = latest_generation(records)
    if not calls:
        return None
    return CallStats(
        attempts=len(calls),
        exhausted=bool(summary and summary.get("exhausted", False)),
        cost=sum(c.get("cost", 0.0) for c in calls),
        input_tokens=sum(c.get("input_tokens", 0) for c in calls),
        output_tokens=sum(c.get("output_tokens", 0) for c in calls),
        seconds=sum(c.get("seconds", 0.0) for c in calls),
        prompt_version=calls[-1].get("prompt_version"),
    )


def node_metrics(
    store: RunStore,
    key: str,
    source: Source,
    config: PipelineConfig,
    padded_shots: int | None = None,
) -> dict[str, float]:
    """按产物的键（n1/…、n2/…、n3/…、n4/…、n5/…）算该节点的程序指标。

    padded_shots 是分镜里程序真正补齐了时长的镜头数（见 genstats.py）；为空时不输出
    “补齐时长的镜头比例”，不能用猜测值代替。
    """
    node = key.split("/", 1)[0]
    if node == "n1":
        return _n1(store.read(key, ChapterUnderstanding), source)
    if node == "n2":
        return _n2(store.read(key, BibleDraft))
    if node == "n3":
        return _n3(store, key, source, config.targets)
    if node == "n4":
        return _n4(store.read(key, Script), source, config.targets)
    if node == "n5":
        return _n5(store.read(key, EpisodeDocument), config.targets, padded_shots)
    raise ValueError(f"不支持的产物 {key}：程序指标只覆盖 n1～n5 的产物")


def _in_range(value: float, bounds: tuple[int, int]) -> bool:
    return bounds[0] <= value <= bounds[1]


def quote_in_chapter(source: Source, chapter: int, quote: str) -> bool:
    """摘录能不能在这一章原文里逐字找到。只去掉首尾空白，不做模糊匹配：标着“照抄原文”，
    就应该真是照抄的。N1 的程序指标和 N2 评委材料里的标记共用这一个口径。"""
    text = "\n".join(p.text for p in source.chapter(chapter).paragraphs)
    return quote.strip() in text


def _n1(understanding: ChapterUnderstanding, source: Source) -> dict[str, float]:
    total = len(source.chapter(understanding.chapter).paragraphs)
    covered = {
        index
        for point in understanding.plot_points
        for index in range(point.paragraphs[0], point.paragraphs[1] + 1)
    }
    # 只数落在本章段落范围内的，防止作者手改出越界的编号把比例撑过 1
    metrics = {"paragraph_coverage": len([i for i in covered if 1 <= i <= total]) / total}
    # 外貌、地点摘录是 N2 标“原文”的证据，编出来的摘录会被当成依据（AGENTS.md 原则 3：
    # 能用程序核对的不交给评委）。没有摘录时不输出，免得 0 条被算成“全部找得到”或“全错”
    quotes = [q for m in understanding.character_mentions for q in m.appearance_quotes]
    quotes += [q for m in understanding.location_mentions for q in m.description_quotes]
    if quotes:
        found = sum(quote_in_chapter(source, understanding.chapter, q) for q in quotes)
        metrics["quote_found_ratio"] = found / len(quotes)
    return metrics


def _n2(bible: BibleDraft) -> dict[str, float]:
    """每个“依据标注”字段算一份：角色的外观和服装、场景的描写。"""
    bases = [b for c in bible.characters for b in (c.appearance_basis, c.outfit_basis)]
    bases += [location.description_basis for location in bible.locations]
    if not bases:
        return {"inferred_ratio": 0.0}
    return {"inferred_ratio": sum(b == Basis.INFERRED for b in bases) / len(bases)}


def _n3(store: RunStore, key: str, source: Source, targets: EpisodeTargets) -> dict[str, float]:
    plan = store.read(key, EpisodePlan)
    points = {
        p.plot_point_id: p
        for n1_key in store.keys("n1/")
        for p in store.read(n1_key, ChapterUnderstanding).plot_points
    }
    dropped_core = sum(
        1
        for d in plan.decisions
        if d.decision == DecisionKind.DROP
        and d.plot_point_id in points
        and points[d.plot_point_id].importance == Importance.CORE
    )
    in_target = 0
    for episode in plan.episodes:
        # 口径与 n3 的偏离提醒一致：保留的情节点加上合并进它们的情节点
        kept = set(episode.plot_point_ids)
        chars = sum(
            source.char_count(points[d.plot_point_id].chapter, *points[d.plot_point_id].paragraphs)
            for d in plan.decisions
            if d.plot_point_id in points and (d.plot_point_id in kept or d.merged_into in kept)
        )
        in_target += _in_range(chars, targets.source_chars)
    return {
        "episode_chars_in_target": in_target / len(plan.episodes),
        "core_points_dropped": float(dropped_core),
    }


def _plain(text: str) -> str:
    """去掉空白和中英文标点，只留汉字、字母、数字；与台词字数（count_speech_chars）同一口径。"""
    return "".join(ch for ch in text if ch.isalnum())


def _n4(script: Script, source: Source, targets: EpisodeTargets) -> dict[str, float]:
    lines = [line for scene in script.scenes for line in scene.lines]
    spoken = [line for line in lines if line.type != LineType.ACTION]
    corpus = _plain("".join(p.text for c in source.chapters for p in c.paragraphs))
    verbatim = sum(_plain(line.text) in corpus for line in spoken)
    # 没有非动作行时记为 0.0 而不是省略：下游汇总按固定的指标名取平均，缺项会让表格错位；
    # 全是动作的剧本本来也没有“忠于原话”可言，记 0 不会误导。
    ratio = verbatim / len(spoken) if spoken else 0.0
    chars = sum(count_speech_chars(line.text) for line in spoken)
    return {
        "verbatim_line_ratio": ratio,
        "dialogue_chars_in_target": float(_in_range(chars, targets.dialogue_chars)),
    }


def _n5(
    document: EpisodeDocument, targets: EpisodeTargets, padded_shots: int | None
) -> dict[str, float]:
    shots = [shot for scene in document.episode.scenes for shot in scene.shots]
    duration = sum(shot.duration_sec for shot in shots)
    metrics = {
        "duration_in_target": float(_in_range(duration, targets.duration_sec)),
        "shots_in_target": float(_in_range(len(shots), targets.shots)),
    }
    if padded_shots is not None and shots:
        metrics["padded_shot_ratio"] = padded_shots / len(shots)
    return metrics
