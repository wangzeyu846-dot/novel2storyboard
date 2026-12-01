"""问题定位绑定本次草稿；不从消息或旧数组下标猜测卡片。"""

import shutil
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from novel2storyboard.pipeline.review import recheck_review1
from novel2storyboard.pipeline.store import BIBLE_DRAFT, PLAN_DRAFT, chapter_key
from novel2storyboard.schema.common import ValidationIssue
from novel2storyboard.server.app import create_app
from novel2storyboard.server.models import AdaptationParameters
from novel2storyboard.server.views.review1 import review1_view


def locate(issues, loaded):
    from novel2storyboard.server.review1_targets import review1_issues

    return [issue.model_dump(mode="json") for issue in review1_issues(issues, loaded)]


@pytest.fixture
def loaded(staged_store, source, config):
    return recheck_review1(staged_store, source, config)[0]


def test_review1_issue_targets_use_current_objects(loaded):
    loaded[BIBLE_DRAFT].characters.reverse()
    issues = [
        ValidationIssue("placeholder", "设定库草稿：characters[0].appearance", "请补充外貌。"),
        ValidationIssue("placeholder", "设定库草稿：characters[1].default_outfit", "请补充服饰。"),
    ]
    wire = locate(issues, loaded)
    assert wire[0]["target"] == {
        "section": "characters",
        "characterId": "C03",
        "field": "appearance",
    }
    assert wire[1]["target"] == {
        "section": "characters",
        "characterId": "C02",
        "field": "defaultOutfit",
    }
    assert wire[1]["where"] == "n2/bible_draft.characters[1].defaultOutfit"


@pytest.mark.parametrize(
    "code,where,target",
    [
        (
            "invalid_value",
            "设定库草稿：characters[0].aliases[1]",
            {"section": "characters", "characterId": "C01", "field": "aliases"},
        ),
        (
            "placeholder",
            "设定库草稿：locations[0].description",
            {"section": "locations", "locationId": "L01", "field": "description"},
        ),
        (
            "paragraph_out_of_range",
            "第 1 章的理解结果：plot_points[0].paragraphs[0]",
            {"section": "chapters", "chapter": 1, "plotPointId": "P01-01", "field": "paragraphs"},
        ),
        (
            "unknown_name",
            "第 1 章的理解结果：plot_points[0].characters[0]",
            {"section": "chapters", "chapter": 1, "plotPointId": "P01-01", "field": "characters"},
        ),
        (
            "invalid_id",
            "第 1 章的理解结果：plot_points[0]",
            {"section": "chapters", "chapter": 1, "plotPointId": "P01-01"},
        ),
        (
            "placeholder",
            "第 1 章的理解结果：summary",
            {"section": "chapters", "chapter": 1, "field": "summary"},
        ),
        (
            "placeholder",
            "第 1 章的理解结果：character_mentions[0].notes",
            {"section": "chapters", "chapter": 1},
        ),
        (
            "not_kept_plot_point",
            "分集计划：episodes[0].plot_point_ids[0]",
            {"section": "episodes", "episodeId": "E01", "field": "plotPointIds"},
        ),
        ("invalid_id", "分集计划：episodes[0]", {"section": "episodes", "episodeId": "E01"}),
        (
            "invalid_merge",
            "分集计划：decisions[0]",
            {"section": "dropped", "plotPointId": "P01-01", "field": "mergedInto"},
        ),
        (
            "missing_reason",
            "分集计划：decisions[1]",
            {"section": "dropped", "plotPointId": "P01-02", "field": "reason"},
        ),
        (
            "placeholder",
            "分集计划：decisions[1].reason",
            {"section": "dropped", "plotPointId": "P01-02", "field": "reason"},
        ),
    ],
)
def test_review1_field_and_card_precision(loaded, code, where, target):
    assert locate([ValidationIssue(code, where, "请检查这一处。")], loaded)[0]["target"] == target


@pytest.mark.parametrize(
    "where,target",
    [
        ("设定库草稿：characters", {"section": "characters"}),
        ("设定库草稿：locations", {"section": "locations"}),
        ("分集计划：episodes", {"section": "episodes"}),
        ("分集计划：decisions", {"section": "dropped"}),
        ("情节点", {"section": "chapters"}),
        ("分集计划", {"section": "episodes"}),
        ("设定库草稿：ignored_names[0].reason", None),
        ("项目设置：aspect_ratio", None),
        ("/private/虚构路径", None),
    ],
)
def test_review1_collection_issues_do_not_invent_ids(loaded, where, target):
    issue = ValidationIssue("duplicate_id", where, "检查 C01 和 P01-01，不解析消息里的编号。")
    assert locate([issue], loaded)[0]["target"] == target


def test_review1_unreadable_and_duplicate_ids_fall_back(loaded):
    bible = loaded.pop(BIBLE_DRAFT)
    issue = ValidationIssue("missing_field", "设定库草稿：characters[0].appearance", "请补全。")
    assert locate([issue], loaded)[0]["target"] == {"section": "characters"}
    loaded[BIBLE_DRAFT] = bible
    bible.characters[1].character_id = "C01"
    assert locate([issue], loaded)[0]["target"] == {"section": "characters"}
    bible.characters[0].character_id = "/private/虚构凭证"
    result = locate([issue], loaded)[0]
    assert result["target"] == {"section": "characters"}
    assert "/private" not in str(result)
    point = loaded[chapter_key(1)].plot_points[0].model_copy(deep=True)
    loaded[chapter_key(2)].plot_points.append(point)
    issue = ValidationIssue("invalid_id", "第 1 章的理解结果：plot_points[0]", "请检查编号。")
    assert locate([issue], loaded)[0]["target"] == {"section": "chapters", "chapter": 1}


def test_review1_invalid_paths_and_identity_never_select_another_card(loaded):
    for path in (
        "characters[99].appearance",
        "characters[-1].appearance",
        "characters[0].appearance.extra",
    ):
        issue = ValidationIssue("invalid_value", f"设定库草稿：{path}", "请检查。")
        assert locate([issue], loaded)[0]["target"] == {"section": "characters"}
    loaded[chapter_key(1)].chapter = 2
    issue = ValidationIssue("invalid_id", "第 2 章的理解结果：plot_points[0]", "章节号有误。")
    assert locate([issue], loaded)[0]["target"] == {"section": "chapters"}
    loaded[PLAN_DRAFT].decisions[0].plot_point_id = "P99-01"
    issue = ValidationIssue("unknown_plot_point", "分集计划：decisions[0]", "情节点不存在。")
    assert locate([issue], loaded)[0]["target"] == {"section": "dropped"}


@pytest.mark.parametrize("chapter", [2, 99])
def test_conflicting_chapter_label_without_loaded_target_is_not_navigable(loaded, chapter):
    loaded.pop(chapter_key(chapter), None)
    issue = ValidationIssue(
        "invalid_id", f"第 {chapter} 章的理解结果：plot_points[0]", "章节号有误。"
    )
    if chapter == 2:
        # 仅原章文件缺失时仍能定位原文章；其他文件冒用该章号后则不能确信。
        assert locate([issue], loaded)[0]["target"] == {"section": "chapters", "chapter": 2}
    loaded[chapter_key(1)].chapter = chapter
    assert locate([issue], loaded)[0]["target"] == {"section": "chapters"}


def test_review1_decision_status_survives_refresh(staged_store, source, config, edit_json):
    def states():
        view = review1_view(staged_store, source, config)
        return {p.plot_point_id: p.decision_status for c in view.chapters for p in c.points}

    assert {key: states()[key] for key in ("P01-01", "P01-02", "P01-03")} == {
        "P01-01": "merge",
        "P01-02": "drop",
        "P01-03": "keep",
    }

    def add_point(data):
        data["plot_points"].append({**data["plot_points"][-1], "plot_point_id": "P01-05"})

    edit_json(staged_store, chapter_key(1), add_point)
    assert states()["P01-05"] == "missing"
    edit_json(staged_store, PLAN_DRAFT, lambda d: d["decisions"][1].update(decision="keep"))
    assert states()["P01-02"] == "keep"
    edit_json(staged_store, PLAN_DRAFT, lambda d: d["decisions"].append(d["decisions"][1]))
    assert states()["P01-02"] == "ambiguous"
    # 点 ID 重复优先于“没有决定”，不能被 dict 合并掉。
    edit_json(staged_store, chapter_key(1), lambda d: d["plot_points"].append(d["plot_points"][-1]))
    assert states()["P01-05"] == "ambiguous"


def test_review1_http_uses_live_targets_for_reads_and_writes(
    tmp_path, staged_store, config, edit_json
):
    app = create_app(
        "token",
        app_data_dir=tmp_path / "app",
        default_config_path=Path(__file__).parents[2] / "n2s.example.toml",
    )
    projects = app.state.projects
    pid = projects.create(
        "审核定位", projects.preview("原文").preview_id, AdaptationParameters()
    ).project_id
    directory = projects.root / "projects" / pid
    shutil.copytree(staged_store.root, directory, dirs_exist_ok=True)
    edit_json(
        staged_store, BIBLE_DRAFT, lambda d: d["characters"][0].update(appearance="【待人工补充】")
    )
    shutil.copyfile(staged_store.path(BIBLE_DRAFT), directory / "n2/bible_draft.json")
    with TestClient(app, headers={"Authorization": "Bearer token"}) as client:
        response = client.get(f"/projects/{pid}/review1")
        assert response.status_code == 200
        data = response.json()
        assert data["readOnly"] is False
        issue = next(i for i in data["issues"] if i["code"] == "placeholder")
        assert issue["target"] == {
            "section": "characters",
            "characterId": "C01",
            "field": "appearance",
        }
        assert data["chapters"][0]["points"][0]["decisionStatus"] == "merge"
        assert client.post(f"/projects/{pid}/review1/edit", json={}).status_code == 422
        rejected = client.post(f"/projects/{pid}/review1/approve")
        assert rejected.status_code == 422
        assert any(
            item["code"] == "placeholder" and item["target"] == issue["target"]
            for item in rejected.json()["issues"]
        )
