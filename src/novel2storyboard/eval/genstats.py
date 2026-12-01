"""产物最近一次生成的统计摘要：调用统计，加上分镜里程序真正补齐了时长的镜头数。

两个用处：结果行的 calls（报告里的一次通过率、重试、tokens、耗时），以及 n5 的程序指标
“补齐时长的镜头比例”。冻结评测集时不复制调用记录（含完整对话），只把这份摘要存成
generation_stats.json，冻结后的节点评测照样有这些数字。
"""

import json
from pathlib import Path

from pydantic import ValidationError

from novel2storyboard.eval.calls import CALLS_DIR, latest_generation, read_call_records
from novel2storyboard.eval.metrics import CallStats, call_stats
from novel2storyboard.pipeline.nodes.n5_storyboard import StoryboardReply
from novel2storyboard.pipeline.store import ArtifactError, RunStore, pristine_key
from novel2storyboard.schema import EpisodeDocument
from novel2storyboard.schema.common import StrictModel
from novel2storyboard.schema.parse import strip_code_fence

GENERATION_STATS_FILE = "generation_stats.json"


class GenerationStats(StrictModel):
    calls: CallStats
    # 只有分镜有：程序补齐了时长的镜头数。拿不到模型原始回复、或这次生成降级了，为空
    padded_shots: int | None = None


def generation_stats(store: RunStore, unit: str, key: str) -> GenerationStats | None:
    """unit 是调用记录名（拆节点一方就是产物键；对照组是 baseline_plan、baseline_episode/E01）。"""
    calls = call_stats(store, unit)
    if calls is None:
        return None
    padded = _padded_shots(store, unit, key) if key.startswith("n5/") else None
    return GenerationStats(calls=calls, padded_shots=padded)


def _padded_shots(store: RunStore, unit: str, key: str) -> int | None:
    """模型回复里的时长和保存的分镜逐镜比较，不同的就是程序补过的（和 n6 的警告同一口径）。

    比较的是原始输出（.pristine）：作者审核时手改的时长不算程序补齐。降级的生成里有保底
    镜头，和回复对不上，不统计。
    """
    calls, summary = latest_generation(read_call_records(store.root / CALLS_DIR).get(unit, []))
    if not calls or summary is None or summary.get("exhausted", False):
        return None
    episode_id = key.removeprefix("n5/")
    saved = pristine_key(episode_id) if store.exists(pristine_key(episode_id)) else key
    try:
        data = json.loads(strip_code_fence(calls[-1].get("reply", "")))
        if isinstance(data, dict) and "storyboard" in data:  # 对照组一次回复里有剧本和分镜
            data = data["storyboard"]
        drafts = [d for scene in StoryboardReply.model_validate(data).scenes for d in scene.shots]
        document = store.read(saved, EpisodeDocument)
    except (ValueError, ValidationError, ArtifactError):
        return None
    shots = [shot for scene in document.episode.scenes for shot in scene.shots]
    if len(shots) != len(drafts):
        return None
    return sum(shot.duration_sec != draft.duration_sec for shot, draft in zip(shots, drafts))


def collect_generation_stats(store: RunStore) -> dict[str, GenerationStats]:
    """运行目录里每个有调用记录的产物的摘要（拆节点一方的运行目录，调用记录名就是产物键）。"""
    found = {}
    for key in sorted(read_call_records(store.root / CALLS_DIR)):
        stats = generation_stats(store, key, key)
        if stats is not None:
            found[key] = stats
    return found


def load_generation_stats(run_dir: Path) -> dict[str, GenerationStats]:
    """冻结目录里的摘要；旧的冻结目录没有这个文件，返回空。"""
    path = run_dir / GENERATION_STATS_FILE
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return {key: GenerationStats.model_validate(value) for key, value in data.items()}
