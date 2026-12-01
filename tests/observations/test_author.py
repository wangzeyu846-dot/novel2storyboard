"""作者操作只在成功提交后记录事实，语义变化与审核动作分别判断。"""

import json

import pytest

from novel2storyboard.pipeline.episode_io import load_episode
from novel2storyboard.server.review1_models import (
    CharacterValues,
    DeletePlotPoint,
    EpisodeValues,
    LocationValues,
    PointValues,
    UpdateCharacter,
    UpdateDecision,
    UpdateEpisode,
    UpdateLocation,
    UpsertPlotPoint,
)


def edit(case, values=None):
    return case.two.edit(case.pid, "E01", case.shot.shot_id, values or case.values)


def test_changed_and_unchanged_save_counts_once(author_case, author_events):
    c = author_case
    edit(c)
    values = c.values.model_copy(update={"summary": "作者改了摘要", "action": "作者改了动作"})
    edit(c, values)
    edit(c, values)
    events = author_events()
    assert [(e.action, e.outcome, e.has_content_change) for e in events] == [
        ("save", "committed", False),
        ("save", "committed", True),
        ("save", "committed", False),
    ]
    assert len({e.operation_id for e in events}) == 3
    assert {e.operation_id for e in author_events("author_operation_started")} == {
        e.operation_id for e in events
    }
    assert all(e.target_kind == "shot" and e.target_id == c.shot.shot_id for e in events)
    assert all(e.source == "fixture" for e in events)
    payload = json.dumps([e.model_dump(mode="json") for e in events], ensure_ascii=False)
    assert "作者改了" not in payload and c.shot.dialogues[0].text not in payload


def test_save_approval_and_automatic_reopen_are_distinct(author_case, author_events):
    c = author_case
    edit(c, c.values.model_copy(update={"summary": "作者保存的镜头"}))
    c.two.approve(c.pid, "E01")
    edit(c, c.values.model_copy(update={"summary": "确认后的再修改"}))
    assert [(e.action, e.has_content_change) for e in author_events()] == [
        ("save", True),
        ("approve", False),
        ("save", True),
    ]
    assert c.store.state("n5/E01").status.value == "awaiting_review"


def test_handle_repeat_and_delete_are_separate(author_case, author_events, edit_json):
    c = author_case

    def mark(doc):
        for scene in doc["episode"]["scenes"]:
            for shot in scene["shots"]:
                if shot["shot_id"] == c.shot.shot_id:
                    shot["status"] = "needs_human"
                    shot["issues"] = ["需要人工处理"]

    edit_json(c.store, "n5/E01", mark)
    for _ in range(2):
        c.two.handle(c.pid, "E01", c.shot.shot_id)
    current = load_episode(c.store, "n5/E01")
    shot = next(s for sc in current.episode.scenes for s in sc.shots if s.shot_id == c.shot.shot_id)
    assert shot.status.value == "draft" and shot.issues == []
    c.two.delete(c.pid, "E01", c.shot.shot_id)
    assert [(e.action, e.has_content_change) for e in author_events()] == [
        ("handle", False),
        ("handle", False),
        ("delete", True),
    ]
    assert not any(e.action == "save" for e in author_events())


@pytest.mark.parametrize("kind", ["character", "location", "episode", "plot", "decision"])
def test_review1_editable_targets_use_actual_content(author_case, author_events, kind):
    from novel2storyboard.pipeline.nodes.n1_understand import ChapterUnderstanding
    from novel2storyboard.pipeline.nodes.n2_bible import BibleDraft
    from novel2storyboard.pipeline.nodes.n3_plan import EpisodePlan

    c = author_case
    bible = c.store.read("n2/bible_draft", BibleDraft)
    plan = c.store.read("n3/plan_draft", EpisodePlan)
    point = c.store.read("n1/ch01", ChapterUnderstanding).plot_points[0]
    card, location, episode, decision = (
        bible.characters[0],
        bible.locations[0],
        plan.episodes[0],
        plan.decisions[0],
    )
    requests = {
        "character": UpdateCharacter(
            kind="updateCharacter",
            character_id=card.character_id,
            values=CharacterValues(**card.model_dump(exclude={"character_id"})),
        ),
        "location": UpdateLocation(
            kind="updateLocation",
            location_id=location.location_id,
            values=LocationValues(**location.model_dump(exclude={"location_id"})),
        ),
        "episode": UpdateEpisode(
            kind="updateEpisode",
            episode_id=episode.episode_id,
            values=EpisodeValues(**episode.model_dump(exclude={"episode_id"})),
        ),
        "plot": UpsertPlotPoint(
            kind="upsertPlotPoint",
            chapter=1,
            plot_point_id=point.plot_point_id,
            values=PointValues(**point.model_dump(exclude={"plot_point_id", "chapter"})),
        ),
        "decision": UpdateDecision(
            kind="updateDecision",
            plot_point_id=decision.plot_point_id,
            decision=decision.decision,
            merged_into=decision.merged_into,
            reason=decision.reason,
        ),
    }
    request = requests[kind]
    c.one.edit(c.pid, request)
    if kind == "decision":
        changed = request.model_copy(update={"reason": "作者修改取舍理由"})
    else:
        field = {
            "character": "appearance",
            "location": "description",
            "episode": "title",
            "plot": "summary",
        }[kind]
        changed = request.model_copy(
            update={"values": request.values.model_copy(update={field: "作者修改内容"})}
        )
    c.one.edit(c.pid, changed)
    c.one.edit(c.pid, changed)
    assert [(e.action, e.has_content_change) for e in author_events()] == [
        ("save", False),
        ("save", True),
        ("save", False),
    ]
    assert all(e.target_kind == ("plot" if kind == "decision" else kind) for e in author_events())


def test_review1_new_point_records_allocated_id_and_delete_separately(author_case, author_events):
    from novel2storyboard.pipeline.nodes.n1_understand import ChapterUnderstanding

    c = author_case
    request = UpsertPlotPoint(
        kind="upsertPlotPoint",
        chapter=1,
        plot_point_id=None,
        values=PointValues(
            summary="作者新增情节点",
            paragraphs=(1, 2),
            importance="color",
            characters=[],
            location=None,
        ),
    )
    c.one.edit(c.pid, request)
    point = next(
        p
        for p in c.store.read("n1/ch01", ChapterUnderstanding).plot_points
        if p.summary == "作者新增情节点"
    )
    c.one.edit(
        c.pid, DeletePlotPoint(kind="deletePlotPoint", chapter=1, plot_point_id=point.plot_point_id)
    )
    assert [(e.action, e.target_id, e.has_content_change) for e in author_events()] == [
        ("save", point.plot_point_id, True),
        ("delete", point.plot_point_id, True),
    ]


def test_review1_approve_is_not_content_save(author_case, author_events):
    author_case.one.approve(author_case.pid)
    assert [
        (e.action, e.target_kind, e.target_id, e.has_content_change) for e in author_events()
    ] == [("approve", "review1", "review1", False)]


def test_mechanical_changes_are_excluded(author_case, author_events, monkeypatch):
    from novel2storyboard.server import review2_service

    original = review2_service.edit_episode_shot

    def change(*args, **kwargs):
        result = original(*args, **kwargs)
        store = args[0]
        doc = load_episode(store, "n5/E01")
        for scene in doc.episode.scenes:
            for shot in scene.shots:
                shot.order += 10
                shot.edited_by_human = True
                shot.issues = ["系统重新整理的提示"]
        store.write_as_author("n5/E01", doc)
        return result

    monkeypatch.setattr(review2_service, "edit_episode_shot", change)
    edit(author_case)
    assert author_events()[0].has_content_change is False
