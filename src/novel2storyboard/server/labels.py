"""桌面展示名称与存储编号分离；合同中的结构化 key 保持原样。"""

import re
from collections import Counter

from novel2storyboard.pipeline.store import RunStore


def artifact_label(key: str) -> str:
    if key == "n2/bible_draft":
        return "设定库草稿"
    if key == "n3/plan_draft":
        return "分集计划"
    if match := re.fullmatch(r"n1/ch(\d+)", key):
        return f"第 {int(match[1])} 章理解"
    if match := re.fullmatch(r"n([45])/E(\d+)", key):
        name = "剧本" if match[1] == "4" else "分镜"
        return f"第 {int(match[2])} 集{name}"
    return key


def display_change(text: str) -> str:
    return re.sub(
        r"n1/ch\d+|n[45]/E\d+|n2/bible_draft|n3/plan_draft",
        lambda match: artifact_label(match[0]),
        text,
    )


def human_change_labels(
    store: RunStore, key: str, changes: list[str], *, include_episode: bool = False
) -> list[str]:
    """只翻译核心给出的镜头键；删镜号取原稿，场号按当前数组位置。"""
    from novel2storyboard.pipeline.episode_io import load_episode
    from novel2storyboard.pipeline.store import ArtifactError, pristine_key

    if not re.fullmatch(r"n5/E[0-9]{2,}", key):
        return [display_change(change) for change in changes]
    eid = key.removeprefix("n5/")
    tables = {}
    for deleted, source_key in ((False, key), (True, pristine_key(eid))):
        labels = {}
        try:
            doc = load_episode(store, source_key)
            if doc.episode.episode_id != eid:
                raise ValueError("剧集不匹配")
            for scene_no, scene in enumerate(doc.episode.scenes, 1):
                orders = Counter(shot.order for shot in scene.shots)
                for shot in scene.shots:
                    label = f"第 {scene_no} 场 · 镜 {shot.order:02d}"
                    labels[shot.shot_id] = (
                        None if shot.shot_id in labels or orders[shot.order] != 1 else label
                    )
        except (ArtifactError, ValueError):
            labels = {}
        tables[deleted] = labels
    result = []
    for change in changes:
        deleted = change.endswith("（已删除）")
        sid = change.removesuffix("（已删除）")
        if change == f"{key}（文件被改动过，且已无法读取）":
            result.append(display_change(change))
            continue
        label = (
            tables[deleted].get(sid)
            if re.fullmatch(re.escape(eid) + r"-S[0-9]{2,}-K[0-9]{2,}", sid)
            else None
        )
        if label is None:
            label = f"第 {int(eid[1:])} 集分镜（镜头位置无法确定）"
        elif include_episode:
            label = f"第 {int(eid[1:])} 集 · {label}"
        result.append(label + ("（已删除）" if deleted else ""))
    return result
