"""单镜头操作复用核心保存：只改最新目标，拒绝时临时作品逐字节不变。"""

import pytest

from novel2storyboard.pipeline.episode_io import load_episode
from novel2storyboard.pipeline.review import confirm_review2
from novel2storyboard.pipeline.runner import human_changes, refresh_staleness
from novel2storyboard.pipeline.store import ArtifactError, Status
from novel2storyboard.schema import PLACEHOLDER, ShotStatus
from novel2storyboard.server.errors import ServiceError
from novel2storyboard.server.review2_targets import review2_issues


def shots(doc):
    return [shot for scene in doc.episode.scenes for shot in scene.shots]


def test_edit_reads_latest_and_preserves_other_shots(board_edit, apply_review2, storage_bytes):
    store, doc, target, values = board_edit
    other = next(shot for shot in shots(doc) if shot.shot_id != target.shot_id)
    other.keyframe = "另一镜头刚保存的新内容"
    store.write_as_author("n5/E01", doc)
    before = storage_bytes(store.root)
    values.keyframe = "作者修改的目标镜头画面"
    assert apply_review2("edit", store, target.shot_id, values) == []
    saved = load_episode(store, "n5/E01")
    expected = doc.model_copy(deep=True)
    next(
        shot for shot in shots(expected) if shot.shot_id == target.shot_id
    ).keyframe = values.keyframe
    assert saved == expected
    after = storage_bytes(store.root)
    assert set(before) == set(after)
    assert {str(p) for p in before if before[p] != after[p]} == {"n5/E01.json", "state.json"}
    assert store.state("n5/E01").status == Status.AWAITING_REVIEW
    assert human_changes(store, "n5/E01") == [target.shot_id, other.shot_id] or human_changes(
        store, "n5/E01"
    ) == [other.shot_id, target.shot_id]


def test_handled_requires_explicit_action_and_no_placeholders(
    board_edit, apply_review2, storage_bytes
):
    store, doc, target, values = board_edit
    target.status = ShotStatus.NEEDS_HUMAN
    target.summary = PLACEHOLDER
    target.characters[0].pose_position = PLACEHOLDER
    target.issues = ["原保底原因"]
    store.write_as_author("n5/E01", doc)
    before = storage_bytes(store.root)
    issues = apply_review2("handle", store, target.shot_id)
    assert [i.code for i in issues] == ["placeholder", "placeholder"]
    assert [i.model_dump()["target"]["field"] for i in review2_issues(issues, "E01", doc)] == [
        "summary",
        "characters[0].posePosition",
    ]
    assert storage_bytes(store.root) == before
    assert apply_review2("edit", store, target.shot_id, values) == []
    saved = next(s for s in shots(load_episode(store, "n5/E01")) if s.shot_id == target.shot_id)
    assert saved.status == "needs_human" and saved.issues == ["原保底原因"]
    assert store.state("n5/E01").degraded
    assert apply_review2("handle", store, target.shot_id) == []
    saved = next(s for s in shots(load_episode(store, "n5/E01")) if s.shot_id == target.shot_id)
    assert saved.status == "draft" and saved.issues == []
    assert not store.state("n5/E01").degraded


def test_repeated_handled_preserves_old_behavior(board_edit, apply_review2, source, config):
    store, _, target, _ = board_edit
    assert confirm_review2(store, "E01", source, config).ok
    before = load_episode(store, "n5/E01")
    assert apply_review2("handle", store, target.shot_id) == []
    assert load_episode(store, "n5/E01") == before
    assert store.state("n5/E01").status == Status.AWAITING_REVIEW


def test_delete_preserves_ids_and_reorders_within_scene(board_edit, apply_review2, storage_bytes):
    store, doc, _, _ = board_edit
    target = doc.episode.scenes[0].shots[0]
    before = storage_bytes(store.root)
    expected_ids = [shot.shot_id for shot in shots(doc) if shot.shot_id != target.shot_id]
    assert apply_review2("delete", store, target.shot_id) == []
    saved = load_episode(store, "n5/E01")
    assert [shot.shot_id for shot in shots(saved)] == expected_ids
    assert [(scene.scene_id, scene.order) for scene in saved.episode.scenes] == [
        (scene.scene_id, scene.order) for scene in doc.episode.scenes
    ]
    assert [s.order for s in saved.episode.scenes[0].shots] == [1, 2]
    assert saved.episode.scenes[1:] == doc.episode.scenes[1:]
    assert f"{target.shot_id}（已删除）" in human_changes(store, "n5/E01")
    after = storage_bytes(store.root)
    assert all(
        after[p] == value
        for p, value in before.items()
        if str(p) not in {"n5/E01.json", "state.json"}
    )


def test_delete_empty_scene_does_not_renumber_other_scenes(board_edit, apply_review2):
    store, doc, _, _ = board_edit
    first = doc.episode.scenes[0]
    first.shots = first.shots[:1]
    store.write_as_author("n5/E01", doc)
    assert apply_review2("delete", store, first.shots[0].shot_id) == []
    assert load_episode(store, "n5/E01").episode.scenes == doc.episode.scenes[1:]


def test_last_shot_delete_is_rejected_without_writes(board_edit, apply_review2, storage_bytes):
    store, doc, _, _ = board_edit
    doc.episode.scenes = doc.episode.scenes[:1]
    doc.episode.scenes[0].shots = doc.episode.scenes[0].shots[:1]
    store.write_as_author("n5/E01", doc)
    before = storage_bytes(store.root)
    issues = apply_review2("delete", store, shots(doc)[0].shot_id)
    assert [(i.code, i.where) for i in issues] == [("invalid_value", "episode.scenes")]
    assert storage_bytes(store.root) == before


@pytest.mark.parametrize("operation", ["edit", "handle", "delete"])
@pytest.mark.parametrize("problem", ["deleted", "duplicate", "wrong_episode"])
def test_target_missing_or_ambiguous_is_rejected(
    board_edit, apply_review2, storage_bytes, operation, problem
):
    store, doc, target, values = board_edit
    if problem == "deleted":
        for scene in doc.episode.scenes:
            scene.shots = [s for s in scene.shots if s.shot_id != target.shot_id]
    elif problem == "duplicate":
        doc.episode.scenes[-1].shots.append(target.model_copy(deep=True))
    else:
        doc.episode.episode_id = "E02"
    store.write_as_author("n5/E01", doc)
    before = storage_bytes(store.root)
    with pytest.raises(ServiceError) as caught:
        apply_review2(operation, store, target.shot_id, values)
    expected = "episode_shot_ambiguous" if problem == "duplicate" else "episode_shot_missing"
    assert caught.value.status_code == 409
    assert caught.value.issues[0].code == expected
    assert "刷新" in caught.value.issues[0].message
    assert storage_bytes(store.root) == before


@pytest.mark.parametrize("operation", ["edit", "handle", "delete"])
def test_unreadable_board_is_not_replaced(board_edit, apply_review2, storage_bytes, operation):
    store, _, target, values = board_edit
    store.path("n5/E01").write_text("{坏文件", encoding="utf-8")
    before = storage_bytes(store.root)
    with pytest.raises(ArtifactError):
        apply_review2(operation, store, target.shot_id, values)
    assert storage_bytes(store.root) == before


def test_save_rejects_missing_script_lines(board_edit, apply_review2, storage_bytes):
    store, doc, target, values = board_edit
    target.line_ids = ["E01-L999"]
    store.write_as_author("n5/E01", doc)
    before = storage_bytes(store.root)
    issues = apply_review2("edit", store, target.shot_id, values)
    assert [(i.code, i.where) for i in issues] == [("unknown_line_id", target.shot_id)]
    assert storage_bytes(store.root) == before


def test_save_preserves_old_input_fingerprint_and_is_not_keep(
    board_edit, apply_review2, source, config
):
    store, _, target, values = board_edit
    store.set_input_fingerprint("n5/E01", "原输入指纹")
    store.mark_stale("n5/E01", "原过期原因")
    assert apply_review2("edit", store, target.shot_id, values) == []
    assert store.state("n5/E01").input_fingerprint == "原输入指纹"
    # 服务任务 4 将在暂存里刷新；核心适配不能偷偷更新指纹冒充 keep。
    refresh_staleness(store, source, config)
    assert store.state("n5/E01").stale_reason
