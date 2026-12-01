"""作者保存入口：保存后的效果要和作者直接改文件完全一样（设计文档 5.4）。"""

import pytest

from novel2storyboard.pipeline.edits import delete_shot, mark_handled, save_board, save_draft
from novel2storyboard.pipeline.episode_io import load_episode
from novel2storyboard.pipeline.llm import FakeLLM
from novel2storyboard.pipeline.review import confirm_review2, review1_is_current
from novel2storyboard.pipeline.runner import rerun
from novel2storyboard.pipeline.store import BIBLE_DRAFT, Status, board_key
from novel2storyboard.schema import ShotStatus

YES = lambda _estimate: True


def all_shots(doc):
    return [shot for scene in doc.episode.scenes for shot in scene.shots]


def test_draft_saved_by_author_reopens_review1(finished, config, reply_text):
    from novel2storyboard.pipeline.nodes.n2_bible import BibleDraft

    store, _ = finished
    assert review1_is_current(store)
    draft = store.read(BIBLE_DRAFT, BibleDraft)
    draft.characters[0].appearance = "改了外貌"
    save_draft(store, BIBLE_DRAFT, draft)
    assert not review1_is_current(store)
    assert store.is_modified(BIBLE_DRAFT)
    report = rerun(
        store, BIBLE_DRAFT, FakeLLM({"n2": [reply_text("n2")]}), config, approve_cost=YES
    )
    assert report.ran == [] and "人工修改" in report.reason


def test_save_draft_rejects_other_keys(finished):
    store, _ = finished
    doc = load_episode(store, board_key("E01"))
    with pytest.raises(ValueError):
        save_draft(store, "n5/E01", doc)


def test_board_saved_by_author_waits_for_review(finished, config, source, reply_text):
    store, _ = finished
    assert confirm_review2(store, "E01", source, config).ok
    doc = load_episode(store, board_key("E01"))
    shot = all_shots(doc)[0]
    shot.keyframe = "作者改过的画面描述"
    assert save_board(store, "E01", doc, source, config) == []
    assert store.state(board_key("E01")).status == Status.AWAITING_REVIEW
    report = rerun(
        store, board_key("E01"), FakeLLM({"n5": [reply_text("n5_E01")]}), config, approve_cost=YES
    )
    assert report.ran == [] and shot.shot_id in report.reason


def test_save_board_rejects_unknown_line_ids(finished, config, source):
    store, _ = finished
    before = store.read_text(board_key("E01"))
    doc = load_episode(store, board_key("E01"))
    all_shots(doc)[0].line_ids = ["E01-L999"]
    issues = save_board(store, "E01", doc, source, config)
    assert issues and "E01-L999" in issues[0].message
    assert store.read_text(board_key("E01")) == before


def test_save_board_line_ref_error_matches_shared_check(finished, config, source):
    from novel2storyboard.pipeline.line_refs import check_line_refs
    from novel2storyboard.pipeline.nodes.n4_script import Script

    store, _ = finished
    doc = load_episode(store, board_key("E01"))
    all_shots(doc)[0].line_ids = ["E01-L999"]
    expected = check_line_refs(doc, store.read("n4/E01", Script))
    before = store.read_text(board_key("E01")), store.state(board_key("E01"))
    assert save_board(store, "E01", doc, source, config) == expected
    assert (store.read_text(board_key("E01")), store.state(board_key("E01"))) == before


def shot_count_warnings(store):
    return [w for w in store.state(board_key("E01")).warnings if "个镜头" in w]


def test_save_board_recomputes_warnings(finished, config, source):
    # 目标范围设得很高，保证镜头数提示一定出现
    narrow = config.model_copy(
        update={"targets": config.targets.model_copy(update={"shots": (100, 200)})}
    )
    store, _ = finished
    doc = load_episode(store, board_key("E01"))
    total = len(all_shots(doc))
    assert save_board(store, "E01", doc, source, narrow) == []
    before = shot_count_warnings(store)
    assert before and all(f"共 {total} 个镜头" in w for w in before)

    for _ in range(total // 2):
        doc = delete_shot(doc, all_shots(doc)[-1].shot_id)
    left = len(all_shots(doc))
    assert left != total
    assert save_board(store, "E01", doc, source, narrow) == []
    after = shot_count_warnings(store)
    assert after and all(f"共 {left} 个镜头" in w for w in after)


def two_shot_first_scene(doc):
    """第一场保证有两个镜头：复制一个镜头并换编号，不依赖夹具的镜头分布。"""
    doc = doc.model_copy(deep=True)
    scene = doc.episode.scenes[0]
    extra = scene.shots[0].model_copy(deep=True)
    extra.shot_id = "TMP-EXTRA"
    scene.shots.append(extra)
    for order, shot in enumerate(scene.shots, start=1):
        shot.order = order
    return doc


def test_mark_handled_and_delete_shot(finished):
    store, _ = finished
    doc = two_shot_first_scene(load_episode(store, board_key("E01")))
    target = all_shots(doc)[0]
    target.status = ShotStatus.NEEDS_HUMAN
    target.issues = ["有问题"]
    doc = mark_handled(doc, target.shot_id)
    handled = all_shots(doc)[0]
    assert handled.status == ShotStatus.DRAFT and handled.issues == []

    doc = delete_shot(doc, target.shot_id)
    first = doc.episode.scenes[0]
    assert target.shot_id not in [s.shot_id for s in first.shots]
    assert [s.order for s in first.shots] == list(range(1, len(first.shots) + 1))


def test_delete_last_shot_removes_scene(finished):
    store, _ = finished
    doc = load_episode(store, board_key("E01"))
    scene = doc.episode.scenes[0]
    only = scene.shots[0]
    scene.shots = [only]
    scenes_before = len(doc.episode.scenes)
    doc = delete_shot(doc, only.shot_id)
    assert len(doc.episode.scenes) == scenes_before - 1
    assert scene.scene_id not in [s.scene_id for s in doc.episode.scenes]


def test_draft_save_then_approve_review1_like_hand_edit(finished, config, source):
    from novel2storyboard.pipeline.nodes.n2_bible import BibleDraft
    from novel2storyboard.pipeline.review import confirm_review1

    store, _ = finished
    draft = store.read(BIBLE_DRAFT, BibleDraft)
    draft.characters[0].appearance = "改了外貌"
    save_draft(store, BIBLE_DRAFT, draft)
    assert not review1_is_current(store)
    assert confirm_review1(store, source, config).ok  # n2s approve review1
    assert review1_is_current(store)


def test_board_save_then_status_and_approve_like_hand_edit(finished, config, source):
    store, _ = finished
    key = board_key("E01")
    assert confirm_review2(store, "E01", source, config).ok
    assert store.state(key).status == Status.APPROVED
    doc = load_episode(store, key)
    edited = next(s for s in all_shots(doc) if s.characters and s.dialogues)
    edited.keyframe = "作者改过的画面描述"
    edited.characters[0].expression = "作者改的表情"
    edited.characters[0].pose_position = "作者改的站位"
    edited.dialogues[0].text = "作者改的台词"
    assert save_board(store, "E01", doc, source, config) == []
    assert store.state(key).status == Status.AWAITING_REVIEW  # n2s status 读到的状态
    saved_shot = next(s for s in all_shots(load_episode(store, key)) if s.shot_id == edited.shot_id)
    assert saved_shot.characters[0].expression == "作者改的表情"
    assert saved_shot.characters[0].pose_position == "作者改的站位"
    assert saved_shot.dialogues[0].text == "作者改的台词"
    assert confirm_review2(store, "E01", source, config).ok
    saved = {s.shot_id: s for s in all_shots(load_episode(store, key))}
    assert saved[edited.shot_id].edited_by_human
    assert store.state(key).status == Status.APPROVED


def _strip_line_ids(store, edit_json):
    def strip(data):
        for scene in data["episode"]["scenes"]:
            for shot in scene["shots"]:
                shot.pop("line_ids", None)

    edit_json(store, board_key("E01"), strip)


def test_save_board_keeps_warnings_it_cannot_recompute_for_old_work(
    finished, config, source, edit_json
):
    """旧作品没有 line_ids：出镜检查重算不了，保存时保留生成时存下的那部分提示。"""
    store, _ = finished
    _strip_line_ids(store, edit_json)
    doc = load_episode(store, board_key("E01"))
    old = "第 2 场第 4 个镜头：出镜的“某某”不在对应情节点的人物里"
    store.write(
        board_key("E01"),
        doc,
        input_fingerprint=store.state(board_key("E01")).input_fingerprint or "",
        status=Status.AWAITING_REVIEW,
        warnings=[old],
    )
    doc = load_episode(store, board_key("E01"))
    assert save_board(store, "E01", doc, source, config) == []
    assert old in store.state(board_key("E01")).warnings
    # 再存一次也不会重复
    assert save_board(store, "E01", load_episode(store, board_key("E01")), source, config) == []
    assert store.state(board_key("E01")).warnings.count(old) == 1


def test_save_board_drops_old_warnings_when_recomputable(finished, config, source):
    """有 line_ids 的新作品：旧提示全部由重算结果取代。"""
    store, _ = finished
    doc = load_episode(store, board_key("E01"))
    store.write(
        board_key("E01"),
        doc,
        input_fingerprint=store.state(board_key("E01")).input_fingerprint or "",
        status=Status.AWAITING_REVIEW,
        warnings=["过时的提示"],
    )
    assert save_board(store, "E01", doc, source, config) == []
    assert "过时的提示" not in store.state(board_key("E01")).warnings
