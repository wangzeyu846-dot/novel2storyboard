"""独立审查发现的完整性和提示正文边界。"""

import pytest
from export_helpers import capture, document, preview, tree

from novel2storyboard.pipeline.episode_io import load_episode
from novel2storyboard.pipeline.review import confirm_review2, dialogue_warnings
from novel2storyboard.server.errors import ServiceError


@pytest.mark.parametrize("key", ["review1/plan", "n5/E01.pristine"])
def test_missing_known_required_artifact_refuses_whole_capture(
    review2_storage_case, source, config, key
):
    projects, store, *_ = review2_storage_case
    assert confirm_review2(store, "E01", source, config).ok
    store.path(key).unlink()
    before = tree(projects.root)
    with pytest.raises(ServiceError) as error:
        preview(review2_storage_case, unconfirmed=False)
    assert error.value.issues[0].code == "project_unreadable"
    assert tree(projects.root) == before


def test_old_project_without_recorded_pristine_remains_readable(review2_storage_case, edit_json):
    _, store, *_ = review2_storage_case
    store.path("n5/E01.pristine").unlink()
    edit_json(store, "state", lambda d: d.pop("n5/E01.pristine"))
    assert preview(review2_storage_case, ids=["E01"]).can_export


@pytest.mark.parametrize("key", ["review1/plan", "n3/plan_draft"])
@pytest.mark.parametrize("bad", ["duplicate", "invalid"])
def test_both_plans_are_validated_even_when_overview_chooses_other(
    review2_storage_case, edit_json, key, bad
):
    _, store, *_ = review2_storage_case

    def change(d):
        if bad == "duplicate":
            d["episodes"].append(d["episodes"][0].copy())
        else:
            d["episodes"][0]["episode_id"] = "../private"

    edit_json(store, key, change)
    with pytest.raises(ServiceError):
        capture(review2_storage_case)


def test_generated_dialogue_warning_preserves_author_quote(review2_storage_case, edit_json):
    _, store, shot, *_ = review2_storage_case

    def change(d):
        for scene in d["episode"]["scenes"]:
            for current in scene["shots"]:
                if current["shot_id"] == shot.shot_id:
                    current["dialogues"][0]["text"] = "请回复 E01，再看 C01。"

    edit_json(store, "n5/E01", change)
    expected = dialogue_warnings(store, "E01", load_episode(store, "n5/E01"))
    output = document(review2_storage_case, ids=["E01"]).episodes[0]
    assert expected and all(w in output.warnings for w in expected)
    assert "请回复 E01，再看 C01。" in "".join(
        d for sc in output.scenes for s in sc.shots for d in s.dialogue
    )


@pytest.mark.parametrize(
    "warning", ["角色C01未出镜", "场景L99需要核对", "情节点P01-01需要核对", "剧本行E01-L01需要核对"]
)
def test_legacy_diagnostics_do_not_expose_internal_ids(review2_storage_case, edit_json, warning):
    _, store, *_ = review2_storage_case
    edit_json(
        store, "n5/E01", lambda d: d["episode"]["scenes"][0]["shots"][0].update(line_ids=None)
    )
    edit_json(store, "state", lambda d: d["n5/E01"].update(warnings=[warning]))
    warnings = document(review2_storage_case, ids=["E01"]).episodes[0].warnings
    assert warnings
    assert all(code not in " ".join(warnings) for code in ("C01", "L99", "P01-01", "E01-L01"))


def test_never_reviewed_project_is_not_treated_as_missing_formal_data(review2_storage_case):
    from export_helpers import selection

    from novel2storyboard.server.export_service import ExportService
    from novel2storyboard.server.models import AdaptationParameters

    projects, *_ = review2_storage_case
    new = projects.create("尚未运行", projects.preview("原文").preview_id, AdaptationParameters())
    result = ExportService(projects).preview(new.project_id, selection())
    assert not result.can_export and not result.episodes
