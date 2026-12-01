"""显示文档只映射同份现有内容，不重建追溯关系。"""

import pytest
from export_helpers import capture, document, selection

from novel2storyboard.schema import StoryBible
from novel2storyboard.schema.enums import zh_label
from novel2storyboard.server.views.episode import episode_view


def test_current_aspect_ratio_comes_from_same_capture_not_old_bible(
    review2_storage_case, edit_json
):
    from novel2storyboard.server.export_document import build_export_document

    _, store, *_ = review2_storage_case
    assert store.read("review1/bible", StoryBible).settings.aspect_ratio == "9:16"
    edit_json(store, "settings", lambda d: d.update(aspect_ratio="16:9"))
    captured = capture(review2_storage_case)
    edit_json(store, "settings", lambda d: d.update(aspect_ratio="9:16"))
    assert captured.data.parameters.aspect_ratio == "16:9"
    assert build_export_document(captured, selection()).aspect_ratio == "16:9"


def test_missing_current_aspect_ratio_does_not_default_to_portrait(review2_storage_case, edit_json):
    from novel2storyboard.server.errors import ServiceError

    _, store, *_ = review2_storage_case
    edit_json(store, "settings", lambda d: d.pop("aspect_ratio"))
    with pytest.raises(ServiceError) as error:
        document(review2_storage_case)
    assert error.value.issues[0].code == "project_unreadable"


@pytest.mark.parametrize("trace", ["exact", "legacy", "missing"])
def test_source_paragraphs_are_identical_to_existing_view(review2_storage_case, edit_json, trace):
    from novel2storyboard.server.export_document import build_export_document

    _, store, *_ = review2_storage_case
    if trace != "exact":

        def change(d):
            for scene in d["episode"]["scenes"]:
                for shot in scene["shots"]:
                    shot["line_ids"] = None
                    if trace == "missing":
                        shot["source_ref"]["chapter"] = 999

        edit_json(store, "n5/E01", change)
    captured = capture(review2_storage_case)
    data = captured.data
    view = episode_view(data.store, "E01", data.source, data.config)
    exported = build_export_document(captured, selection(ids=["E01"]))
    shots = [s for sc in exported.episodes[0].scenes for s in sc.shots]
    for actual, card in zip(shots, view.shots, strict=True):
        assert actual.source_paragraphs == [
            f"第 {p.chapter} 章 · 第 {p.index} 段：{p.text}" for p in card.trace.paragraphs
        ]
        assert ("近似追溯" in (actual.trace_notice or "")) == card.trace.approximate
        assert ("未取得原文段落" in (actual.trace_notice or "")) == (not card.trace.paragraphs)


def test_labels_keep_names_dialogue_types_and_story_text(review2_storage_case):
    result = document(review2_storage_case, ids=["E01"])
    captured = capture(review2_storage_case)
    data = captured.data
    view = episode_view(data.store, "E01", data.source, data.config)
    actual = [s for sc in result.episodes[0].scenes for s in sc.shots]
    assert result.episodes[0].label == "第 1 集"
    assert result.episodes[0].scenes[0].label == "第 1 场"
    for out, card in zip(actual, view.shots, strict=True):
        shot = card.shot
        assert out.label == f"镜 {shot.order:02d}"
        assert (out.shot_size, out.camera_angle, out.camera_move, out.beat) == tuple(
            zh_label(v)
            for v in (shot.shot_size, shot.camera_angle, shot.camera_movement, shot.beat)
        )
        assert shot.summary in out.image and shot.keyframe in out.image
        assert out.action == shot.action
        for rendered, character in zip(out.characters, shot.characters, strict=True):
            assert view.character_names[character.character_id] in rendered
            assert character.expression in rendered and character.pose_position in rendered
            assert character.character_id not in rendered
        for rendered, dialogue in zip(out.dialogue, shot.dialogues, strict=True):
            assert dialogue.text in rendered and zh_label(dialogue.type) in rendered
            if dialogue.speaker_id:
                assert view.character_names[dialogue.speaker_id] in rendered
                assert dialogue.speaker_id not in rendered


def test_unknown_names_are_not_fabricated(review2_storage_case, edit_json):
    _, store, *_ = review2_storage_case

    def change(d):
        scene = d["episode"]["scenes"][0]
        scene["location_id"] = "L99"
        for shot in scene["shots"]:
            for c in shot["characters"]:
                c["character_id"] = "C99"
                break
            for line in shot["dialogues"]:
                if line["speaker_id"]:
                    line["speaker_id"] = "C99"

    edit_json(store, "n5/E01", change)
    result = document(review2_storage_case, ids=["E01"])
    scene = result.episodes[0].scenes[0]
    assert scene.location_name is None and scene.time_of_day_label
    assert "interior" not in scene.model_dump() and "exterior" not in scene.model_dump()
    assert any("未知角色" in c for s in scene.shots for c in s.characters)
    assert any("未知角色" in d for s in scene.shots for d in s.dialogue)


@pytest.mark.parametrize("needs_human", [True, False])
def test_fallback_and_plain_placeholder_are_visible(
    review2_storage_case, make_fallback, edit_json, needs_human
):
    _, store, *_ = review2_storage_case
    make_fallback(store, edit_json, needs_human=needs_human)
    result = document(review2_storage_case, ids=["E01"])
    shot = result.episodes[0].scenes[0].shots[0]
    assert "待补全" in shot.markers
    assert ("需人工处理（保底）" in shot.markers) == needs_human
    assert shot.status_label == "未确认"


def test_issue_mention_of_placeholder_does_not_mark_content_incomplete(
    review2_storage_case, edit_json
):
    _, store, *_ = review2_storage_case
    edit_json(
        store,
        "n5/E01",
        lambda d: d["episode"]["scenes"][0]["shots"][0].update(
            issues=["历史原因提到【待人工补充】，现已补全"]
        ),
    )
    shot = document(review2_storage_case, ids=["E01"]).episodes[0].scenes[0].shots[0]
    assert "待补全" not in shot.markers
