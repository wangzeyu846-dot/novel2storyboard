"""分镜的整集提示：镜头数、总时长偏离目标，出镜角色不在对应情节点里。

生成时（check_storyboard）和作者改完分镜后重查都用同一份判断，所以只依赖保存的分镜文件
本身，不依赖模型草稿。
"""

from novel2storyboard.pipeline.nodes.n5_storyboard import N5Context
from novel2storyboard.pipeline.nodes.presence import shot_presence_results
from novel2storyboard.schema import EpisodeDocument


def episode_level_warnings(doc: EpisodeDocument, ctx: N5Context) -> list[str]:
    """整集级：镜头数、总时长。"""
    shots = [shot for scene in doc.episode.scenes for shot in scene.shots]
    total = sum(shot.duration_sec for shot in shots)
    warnings: list[str] = []
    low, high = ctx.targets.shots
    if not low <= len(shots) <= high:
        warnings.append(f"这一集共 {len(shots)} 个镜头，偏离了目标范围 {low}～{high} 个")
    low, high = ctx.targets.duration_sec
    if not low <= total <= high:
        warnings.append(f"这一集总时长约 {total:g} 秒，偏离了目标范围 {low}～{high} 秒")
    return warnings


def shot_warnings(doc: EpisodeDocument, ctx: N5Context) -> dict[str, list[str]]:
    """镜头级提示，按镜头编号归类。界面把它挂到镜头卡上。"""
    shots = [[shot.shot_id for shot in scene.shots] for scene in doc.episode.scenes]
    found: dict[str, list[str]] = {}
    for r in shot_presence_results(doc.episode, ctx):
        found.setdefault(shots[r.scene_no - 1][r.shot_no - 1], []).append(r.message)
    return found


def episode_warnings(doc: EpisodeDocument, ctx: N5Context) -> list[str]:
    """存进 state 的全部提示：整集级在前，镜头级在后。"""
    return episode_level_warnings(doc, ctx) + [
        r.message for r in shot_presence_results(doc.episode, ctx)
    ]
