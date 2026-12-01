"""失败响应保留结构化问题，拒绝时整个作品和索引逐字节不变。"""

from uuid import uuid4

import pytest


@pytest.mark.parametrize(
    "change_index,field,value,target,message",
    [
        (
            2,
            "appearance",
            "",
            {"section": "characters", "characterId": "C01", "field": "appearance"},
            "不能为空，请填写内容。",
        ),
        (
            3,
            "description",
            "   ",
            {"section": "locations", "locationId": "L01", "field": "description"},
            "不能为空，请填写内容。",
        ),
        (
            4,
            "synopsis",
            "作者不应回显的内容" * 20,
            {"section": "episodes", "episodeId": "E01", "field": "synopsis"},
            "请缩短内容，最多 150 个字。",
        ),
        (
            4,
            "plotPointIds",
            [],
            {"section": "episodes", "episodeId": "E01", "field": "plotPointIds"},
            "至少需要 1 项，请补充。",
        ),
    ],
)
def test_review1_request_limits_are_specific_and_keep_targets(
    review1_http, review1_changes, storage_bytes, change_index, field, value, target, message
):
    app, client, pid, _ = review1_http
    change = review1_changes[change_index]
    change["values"][field] = value
    before = storage_bytes(app.state.projects.root)
    response = client.post(f"/projects/{pid}/review1/edit", json=change)
    assert response.status_code == 422
    issue = response.json()["issues"][0]
    assert issue["code"] == "invalid_parameter"
    assert issue["target"] == target
    assert issue["message"] == message
    assert not any(char.isascii() and char.isalpha() for char in issue["message"])
    assert "作者不应回显的内容" not in response.text
    assert storage_bytes(app.state.projects.root) == before


@pytest.mark.parametrize(
    "kind", ["missing", "duplicate", "builtin", "format", "unknown", "private"]
)
def test_edit_rejections_keep_target_and_do_not_write(
    review1_http,
    review1_changes,
    storage_bytes,
    assert_failed_author_operation,
    edit_json,
    kind,
):
    app, client, pid, store = review1_http
    change = review1_changes[2]
    code, status = "invalid_parameter", 422
    target = {"section": "characters", "characterId": "C01", "field": "appearance"}
    if kind == "missing":
        change["characterId"] = "C99"
        code, status = "review1_target_missing", 409
        target = {"section": "characters", "characterId": "C99"}
    elif kind == "duplicate":
        edit_json(store, "n2/bible_draft", lambda d: d["characters"].append(d["characters"][0]))
        code, status = "review1_target_ambiguous", 409
        target = {"section": "characters"}
    elif kind == "builtin":
        change["characterId"] = "C00"
        code, status = "read_only_builtin", 403
        target = {"section": "characters", "characterId": "C00"}
    elif kind == "format":
        change["values"]["appearance"] = ""
    elif kind == "unknown":
        change["values"]["/private/secret"] = "sk-do-not-return"
        target = {"section": "characters", "characterId": "C01"}
    else:
        change["characterId"] = "/private/secret"
        code, status = "review1_target_missing", 409
        target = {"section": "characters"}
    before = storage_bytes(app.state.projects.root)
    response = client.post(f"/projects/{pid}/review1/edit", json=change)
    assert response.status_code == status
    assert response.json()["issues"][0]["code"] == code
    assert response.json()["issues"][0]["target"] == target
    assert "secret" not in response.text and "sk-do-not-return" not in response.text
    assert_failed_author_operation(
        app.state.projects.root,
        pid,
        before,
        expected=int(kind in {"missing", "duplicate", "builtin"}),
    )


@pytest.mark.parametrize("operation", ["edit", "approve"])
@pytest.mark.parametrize(
    "broken", ["missing", "invalid_json", "invalid_model", "source", "state", "symlink"]
)
def test_unreadable_or_missing_artifact_is_never_overwritten(
    review1_http,
    review1_changes,
    storage_bytes,
    edit_json,
    operation,
    broken,
):
    app, client, pid, store = review1_http
    path = store.path("n2/bible_draft")
    expected = "project_unreadable"
    if broken == "missing":
        path.unlink()
        expected = "missing_artifact"
    elif broken == "invalid_model":
        edit_json(store, "n2/bible_draft", lambda d: d["characters"][0].pop("appearance"))
        expected = "missing_field"
    elif broken == "symlink":
        path.unlink()
        path.symlink_to(store.path("source"))
    else:
        if broken in {"source", "state"}:
            path = store.path(broken)
        path.write_text("{损坏 /private/secret sk-private")
    before = storage_bytes(app.state.projects.root)
    response = client.post(
        f"/projects/{pid}/review1/{operation}",
        **({"json": review1_changes[2]} if operation == "edit" else {}),
    )
    assert response.status_code == 409
    assert expected in {i["code"] for i in response.json()["issues"]}
    assert "secret" not in response.text and "sk-private" not in response.text
    assert storage_bytes(app.state.projects.root) == before


@pytest.mark.parametrize("operation", ["edit", "approve"])
def test_writes_require_auth_and_valid_registered_project(
    review1_http, review1_changes, storage_bytes, operation
):
    app, client, pid, _ = review1_http
    kwargs = {"json": review1_changes[2]} if operation == "edit" else {}
    before = storage_bytes(app.state.projects.root)
    assert (
        client.post(
            f"/projects/{pid}/review1/{operation}",
            headers={"Authorization": "Bearer invalid-token"},
            **kwargs,
        ).status_code
        == 401
    )
    for invalid in ("not-a-project", str(uuid4())):
        response = client.post(f"/projects/{invalid}/review1/{operation}", **kwargs)
        assert response.status_code == 404
        assert response.json()["issues"][0]["code"] == "project_not_found"
    assert storage_bytes(app.state.projects.root) == before


def test_linked_delete_schema_failure_has_list_target(
    review1_http, review1_changes, edit_json, storage_bytes, assert_failed_author_operation
):
    app, client, pid, store = review1_http
    edit_json(store, "n3/plan_draft", lambda d: d["episodes"][0].update(plot_point_ids=["P01-02"]))
    before = storage_bytes(app.state.projects.root)
    response = client.post(f"/projects/{pid}/review1/edit", json=review1_changes[1])
    assert response.status_code == 422
    assert response.json()["issues"][0]["target"] == {
        "section": "episodes",
        "episodeId": "E01",
        "field": "plotPointIds",
    }
    assert_failed_author_operation(app.state.projects.root, pid, before)


def test_approval_rejects_extra_business_payload(review1_http, storage_bytes):
    app, client, pid, _ = review1_http
    before = storage_bytes(app.state.projects.root)
    response = client.post(f"/projects/{pid}/review1/approve", json={"force": True})
    assert response.status_code == 422
    assert response.json()["issues"][0]["code"] == "invalid_parameter"
    assert storage_bytes(app.state.projects.root) == before


@pytest.mark.parametrize("operation", ["approve", "delete"])
def test_invalid_point_chapter_is_reported_and_can_be_deleted(
    review1_http, edit_json, storage_bytes, assert_failed_author_operation, operation
):
    app, client, pid, store = review1_http
    edit_json(store, "n1/ch01", lambda d: d["plot_points"][3].update(chapter=999))
    before = storage_bytes(app.state.projects.root)
    if operation == "approve":
        response = client.post(f"/projects/{pid}/review1/approve")
        assert response.status_code == 422
        issue = next(i for i in response.json()["issues"] if i["code"] == "invalid_id")
        assert issue["target"] == {"section": "chapters", "chapter": 1}
        assert_failed_author_operation(app.state.projects.root, pid, before)
    else:
        response = client.post(
            f"/projects/{pid}/review1/edit",
            json={
                "kind": "deletePlotPoint",
                "chapter": 1,
                "plotPointId": "P01-04",
            },
        )
        assert response.status_code == 200
        assert not any(i["code"] == "invalid_id" for i in response.json()["issues"])
        assert not any(
            p["plotPointId"] == "P01-04" for p in response.json()["chapters"][0]["points"]
        )
        assert client.get(f"/projects/{pid}/review1").json() == response.json()
