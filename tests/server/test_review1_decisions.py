"""取舍恢复、新增决定与删除引用沿用核心规则，不替作者自动分集。"""

import pytest

from novel2storyboard.pipeline.nodes.n1_understand import ChapterUnderstanding
from novel2storyboard.pipeline.nodes.n3_plan import EpisodePlan
from novel2storyboard.pipeline.review import recheck_review1
from novel2storyboard.pipeline.store import PLAN_DRAFT, chapter_key


def test_restore_requires_episode_assignment(
    staged_store, source, config, apply_review1, review1_changes
):
    apply_review1(review1_changes[5])
    issues = recheck_review1(staged_store, source, config)[1]
    assert [i.code for i in issues] == ["unassigned_plot_point"]
    assert "P01-02" in issues[0].message
    first = staged_store.read(PLAN_DRAFT, EpisodePlan).episodes[0]
    apply_review1(
        {
            "kind": "updateEpisode",
            "episodeId": "E01",
            "values": {
                "title": first.title,
                "synopsis": first.synopsis,
                "hook": first.hook,
                "plotPointIds": ["P01-02", *first.plot_point_ids],
            },
        }
    )
    assert recheck_review1(staged_store, source, config)[1] == []


def test_new_point_can_receive_decision(
    staged_store, source, config, apply_review1, review1_changes
):
    apply_review1(review1_changes[0])
    prior = staged_store.read(PLAN_DRAFT, EpisodePlan)
    assert "missing_decision" in {i.code for i in recheck_review1(staged_store, source, config)[1]}
    apply_review1(
        {
            "kind": "updateDecision",
            "plotPointId": "P01-05",
            "decision": "keep",
            "mergedInto": "忽略此值",
        }
    )
    plan = staged_store.read(PLAN_DRAFT, EpisodePlan)
    assert [d.plot_point_id for d in plan.decisions[:3]] == ["P01-01", "P01-05", "P01-02"]
    assert plan.decisions[1].reason is None and plan.decisions[1].merged_into is None
    assert [d for d in plan.decisions if d.plot_point_id != "P01-05"] == prior.decisions
    assert plan.episodes == prior.episodes
    assert [i.code for i in recheck_review1(staged_store, source, config)[1]] == [
        "unassigned_plot_point"
    ]


@pytest.mark.parametrize("reason", [{}, {"reason": None}, {"reason": "作者的新理由"}])
@pytest.mark.parametrize(
    "decision,merged_into", [("keep", "P01-03"), ("drop", "P01-03"), ("merge", "P01-03")]
)
def test_decision_updates_only_target_and_preserves_optional_reason(
    staged_store, source, config, apply_review1, reason, decision, merged_into
):
    prior = staged_store.read(PLAN_DRAFT, EpisodePlan)
    apply_review1(
        {
            "kind": "updateDecision",
            "plotPointId": "P01-02",
            "decision": decision,
            "mergedInto": merged_into,
            **reason,
        }
    )
    saved = staged_store.read(PLAN_DRAFT, EpisodePlan)
    expected = prior.model_dump()
    expected["decisions"][1].update(
        decision=decision, merged_into=merged_into if decision == "merge" else None, **reason
    )
    assert saved.model_dump() == expected
    issues = recheck_review1(staged_store, source, config)[1]
    assert ("missing_reason" in {i.code for i in issues}) == (
        reason == {"reason": None} and decision != "keep"
    )


def test_delete_point_cleans_only_its_references(
    staged_store, source, config, apply_review1, edit_json
):
    def duplicate_references(data):
        data["decisions"].append(data["decisions"][2].copy())
        data["episodes"][0]["plot_point_ids"].append("P01-03")
        data["episodes"][1]["plot_point_ids"].append("P01-03")

    edit_json(staged_store, PLAN_DRAFT, duplicate_references)
    prior_plan = staged_store.read(PLAN_DRAFT, EpisodePlan)
    prior_chapter = staged_store.read(chapter_key(1), ChapterUnderstanding)
    apply_review1({"kind": "deletePlotPoint", "chapter": 1, "plotPointId": "P01-03"})
    saved = staged_store.read(PLAN_DRAFT, EpisodePlan)
    expected = prior_plan.model_dump()
    expected["decisions"] = [d for d in expected["decisions"] if d["plot_point_id"] != "P01-03"]
    for episode in expected["episodes"]:
        episode["plot_point_ids"] = [pid for pid in episode["plot_point_ids"] if pid != "P01-03"]
    assert saved.model_dump() == expected
    expected_chapter = prior_chapter.model_dump()
    del expected_chapter["plot_points"][2]
    assert staged_store.read(chapter_key(1), ChapterUnderstanding).model_dump() == expected_chapter
    issues = recheck_review1(staged_store, source, config)[1]
    assert [i.code for i in issues] == ["invalid_merge"]
    assert saved.decisions[0].merged_into == "P01-03"


@pytest.mark.parametrize("referenced", [False, True])
def test_reused_point_id_does_not_silently_retarget_merge(
    staged_store, source, config, apply_review1, review1_changes, edit_json, referenced
):
    if referenced:
        edit_json(
            staged_store, PLAN_DRAFT, lambda d: d["decisions"][0].update(merged_into="P01-04")
        )
    apply_review1({"kind": "deletePlotPoint", "chapter": 1, "plotPointId": "P01-04"})
    apply_review1(review1_changes[0])
    chapter = staged_store.read(chapter_key(1), ChapterUnderstanding)
    new_point = next(p for p in chapter.plot_points if p.summary == "作者补充的情节点")
    apply_review1(
        {
            "kind": "updateDecision",
            "plotPointId": new_point.plot_point_id,
            "decision": "keep",
            "mergedInto": None,
        }
    )
    issues = recheck_review1(staged_store, source, config)[1]
    assert ("invalid_merge" in {i.code for i in issues}) == referenced
    # 不建立历史编号表；仅仍有引用的旧编号不能被新剧情接走。
    assert new_point.plot_point_id == ("P01-05" if referenced else "P01-04")


@pytest.mark.parametrize("empty", ["chapter", "episode"])
def test_delete_rejects_empty_artifact_before_any_save(
    staged_store, apply_review1, review1_disk, edit_json, empty
):
    from novel2storyboard.server.draft_edits import DraftValidationError

    if empty == "chapter":
        edit_json(
            staged_store, chapter_key(1), lambda d: d.update(plot_points=[d["plot_points"][2]])
        )
    else:
        edit_json(
            staged_store, PLAN_DRAFT, lambda d: d["episodes"][0].update(plot_point_ids=["P01-03"])
        )
    before = review1_disk()
    with pytest.raises(DraftValidationError) as caught:
        apply_review1({"kind": "deletePlotPoint", "chapter": 1, "plotPointId": "P01-03"})
    assert caught.value.issues[0].code == "invalid_value"
    assert "至少需要 1 项" in caught.value.issues[0].message
    assert review1_disk() == before
