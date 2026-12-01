"""默认确认范围与实际统计均由 Python 给出。"""

import pytest
from export_helpers import capture, document, preview, selection, tree
from pydantic import ValidationError

from novel2storyboard.pipeline.review import confirm_review2
from novel2storyboard.pipeline.store import Status
from novel2storyboard.server.errors import ServiceError


def test_all_pending_defaults_to_empty_but_explicit_switch_allows_export(review2_storage_case):
    result = preview(review2_storage_case, unconfirmed=False)
    assert not result.can_export and result.selection.episode_ids == []
    assert result.selected_episode_count == result.selected_shot_count == 0
    assert "暂无已确认" in result.blocked_issues[0].message
    assert all(e.review_state == "unconfirmed" and e.shot_count > 0 for e in result.episodes)
    assert all(not e.selectable and e.unavailable_reason for e in result.episodes)
    allowed = preview(review2_storage_case)
    assert allowed.can_export and allowed.selection.episode_ids == ["E01", "E02"]
    assert all(
        e.selectable and e.selected and e.unavailable_reason is None for e in allowed.episodes
    )
    doc = document(review2_storage_case)
    assert doc.has_unconfirmed and all(e.status_label == "未确认" for e in doc.episodes)
    assert all(
        s.status_label == "未确认" for e in doc.episodes for sc in e.scenes for s in sc.shots
    )


def test_only_effectively_approved_episode_is_selected(review2_storage_case, source, config):
    projects, store, *_ = review2_storage_case
    assert confirm_review2(store, "E01", source, config).ok
    before = tree(projects.root)
    result = preview(review2_storage_case, unconfirmed=False)
    assert result.can_export and result.selection.episode_ids == ["E01"]
    assert result.episodes[0].review_state == "confirmed"
    assert result.episodes[1].review_state == "unconfirmed"
    assert not document(review2_storage_case, unconfirmed=False).has_unconfirmed
    assert tree(projects.root) == before


@pytest.mark.parametrize(
    "change", ["edit", "n4_stale", "n5_stale", "review1", "fallback", "placeholder"]
)
def test_invalidated_approval_is_not_default_export(
    review2_storage_case, source, config, edit_json, make_fallback, change
):
    projects, store, *_ = review2_storage_case
    assert confirm_review2(store, "E01", source, config).ok
    if change == "edit":
        edit_json(
            store,
            "n5/E01",
            lambda d: d["episode"]["scenes"][0]["shots"][0].update(summary="作者后改"),
        )
    elif change in {"n4_stale", "n5_stale"}:
        store.mark_stale(change[:2] + "/E01", "作者尚未确认的过期原因")
    elif change == "review1":
        edit_json(store, "n3/plan_draft", lambda d: d["episodes"][0].update(title="改过计划"))
    else:
        make_fallback(store, edit_json, needs_human=change == "fallback")
    before = tree(projects.root)
    result = preview(review2_storage_case, unconfirmed=False)
    assert not result.can_export
    option = result.episodes[0]
    assert option.review_state == "unconfirmed" and option.unavailable_reason
    assert option.shot_count > 0 and option.total_duration_seconds > 0
    assert preview(review2_storage_case).can_export
    assert tree(projects.root) == before


@pytest.mark.parametrize("ids", [[], ["E99"], ["E01", "E99"]])
def test_empty_or_unknown_explicit_selection_never_silently_drops_items(review2_storage_case, ids):
    result = preview(review2_storage_case, ids=ids)
    assert not result.can_export and result.blocked_issues
    assert result.selection.episode_ids == ids
    with pytest.raises(ServiceError):
        document(review2_storage_case, ids=ids)


def test_explicit_unconfirmed_and_duplicate_lists_are_rejected(review2_storage_case):
    result = preview(review2_storage_case, ids=["E01"], unconfirmed=False)
    assert not result.can_export and result.blocked_issues
    with pytest.raises(ValidationError):
        selection(ids=["E01", "E01"])


def test_unbuilt_episode_has_null_stats_and_reason(review2_storage_case):
    _, store, *_ = review2_storage_case
    for key in ("n4/E02", "n5/E02"):
        store.path(key).unlink()
        store.set_status(key, Status.PENDING)
    result = preview(review2_storage_case)
    option = result.episodes[1]
    assert option.review_state == "unavailable" and not option.selectable
    assert option.shot_count is option.total_duration_seconds is option.summary_label is None
    assert "尚未生成" in option.unavailable_reason
    assert result.selection.episode_ids == ["E01"]
    assert not preview(review2_storage_case, ids=["E01", "E02"]).can_export


def test_missing_generated_or_mismatched_episode_is_not_pending(review2_storage_case, edit_json):
    _, store, *_ = review2_storage_case
    edit_json(store, "n5/E01", lambda d: d["episode"].update(episode_id="E02"))
    with pytest.raises(ServiceError):
        capture(review2_storage_case)
    store.path("n5/E01").unlink()
    with pytest.raises(ServiceError):
        capture(review2_storage_case)


def test_stats_use_current_shots_and_fractional_total(review2_storage_case, edit_json):
    from copy import deepcopy

    _, store, *_ = review2_storage_case

    def nineteen(d):
        sc = d["episode"]["scenes"][0]
        base = sc["shots"][0]
        sc["shots"] = [
            dict(
                deepcopy(base),
                shot_id=f"E01-S01-K{i:02d}",
                order=i,
                duration_sec=4 if i < 19 else 6,
            )
            for i in range(1, 20)
        ]
        d["episode"]["scenes"] = [sc]

    edit_json(store, "n5/E01", nineteen)
    option = preview(review2_storage_case).episodes[0]
    assert (option.shot_count, option.total_duration_seconds, option.summary_label) == (
        19,
        78,
        "19 镜 · 78 秒",
    )

    def shorter(d):
        d["episode"]["scenes"][0]["shots"].pop()
        for shot in d["episode"]["scenes"][0]["shots"]:
            shot["duration_sec"] = 1.25

    edit_json(store, "n5/E01", shorter)
    option = preview(review2_storage_case).episodes[0]
    assert (option.shot_count, option.total_duration_seconds, option.summary_label) == (
        18,
        22.5,
        "18 镜 · 22.5 秒",
    )


def test_revision_binds_content_status_selection_and_format(review2_storage_case, edit_json):
    _, store, *_ = review2_storage_case
    first = preview(review2_storage_case)
    assert preview(review2_storage_case).revision == first.revision
    assert preview(review2_storage_case, ids=["E01"]).revision != first.revision
    assert preview(review2_storage_case, format="pdf").revision != first.revision
    assert preview(review2_storage_case, unconfirmed=False).revision != first.revision
    store.mark_stale("n4/E01", "测试过期")
    stale = preview(review2_storage_case).revision
    assert stale != first.revision
    edit_json(store, "settings", lambda d: d.update(aspect_ratio="16:9"))
    assert preview(review2_storage_case).revision != stale


def test_removed_project_cannot_export_cached_snapshot(review2_storage_case):
    projects, store, *_ = review2_storage_case
    capture(review2_storage_case)
    projects.remove(store.root.name)
    with pytest.raises(ServiceError) as error:
        preview(review2_storage_case)
    assert error.value.issues[0].code == "project_not_found"
