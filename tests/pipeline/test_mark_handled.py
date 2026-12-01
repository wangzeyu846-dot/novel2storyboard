"""“标记为已处理”：还有“【待人工补充】”的保底镜头不能被放行（设计文档 5.4）。"""

import pytest

from novel2storyboard.pipeline.edits import ShotNotReady, mark_handled
from novel2storyboard.pipeline.episode_io import load_episode
from novel2storyboard.pipeline.store import board_key
from novel2storyboard.schema import PLACEHOLDER, ShotStatus


def _fallback_doc(store):
    doc = load_episode(store, board_key("E01"))
    shot = doc.episode.scenes[0].shots[0]
    shot.status, shot.issues = ShotStatus.NEEDS_HUMAN, ["模型多次输出不合格"]
    shot.summary = shot.keyframe = PLACEHOLDER
    return doc, shot


def test_mark_handled_refused_while_placeholders_remain(finished):
    store, _ = finished
    doc, shot = _fallback_doc(store)
    with pytest.raises(ShotNotReady) as err:
        mark_handled(doc, shot.shot_id)
    message = str(err.value)
    assert PLACEHOLDER in message and "summary" in message and "keyframe" in message
    assert shot.status == ShotStatus.NEEDS_HUMAN  # 原文档没被改


def test_mark_handled_allowed_after_filling_in(finished):
    store, _ = finished
    doc, shot = _fallback_doc(store)
    shot.summary, shot.keyframe = "林晚推门而入", "门口逆光"
    handled = mark_handled(doc, shot.shot_id).episode.scenes[0].shots[0]
    assert handled.status == ShotStatus.DRAFT and handled.issues == []


def test_issues_text_alone_does_not_block(finished):
    """issues 里会写“原文：……”，只看内容字段，不能因为 issues 含占位字样就拒绝。"""
    store, _ = finished
    doc, shot = _fallback_doc(store)
    shot.summary, shot.keyframe = "林晚推门而入", "门口逆光"
    shot.issues = [f"需要补：{PLACEHOLDER}"]
    assert mark_handled(doc, shot.shot_id)
