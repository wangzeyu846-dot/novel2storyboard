"""格式和核心拒绝都准确定位；业务文件不变，合法操作失败只追加观察。"""

import pytest


@pytest.mark.parametrize(
    "field,value,target,message",
    [
        ("summary", "长" * 31, "summary", "请缩短内容，最多 30 个字。"),
        ("keyframe", "", "keyframe", "不能为空，请填写内容。"),
        ("durationSec", 0.5, "durationSec", "请输入不小于 1 的数值。"),
        (
            "characters",
            [{"characterId": "C01", "expression": "", "posePosition": "右侧"}],
            "characters[0].expression",
            "不能为空，请填写内容。",
        ),
        ("dialogues", [""], "dialogues[0].text", "不能为空，请填写内容。"),
    ],
)
def test_edit_request_validation_errors_target_shot_fields(
    review2_http, storage_bytes, field, value, target, message
):
    app, client, pid, _, shot, values = review2_http
    values[field] = value
    before = storage_bytes(app.state.projects.root)
    response = client.post(f"/projects/{pid}/episodes/E01/shots/{shot.shot_id}/edit", json=values)
    assert response.status_code == 422
    issue = response.json()["issues"][0]
    assert issue["target"] == {
        "section": "shot",
        "episodeId": "E01",
        "shotId": shot.shot_id,
        "field": target,
    }
    assert "请" in issue["message"] and field not in issue["message"]
    assert issue["message"] == message
    assert not any(char.isascii() and char.isalpha() for char in issue["message"])
    assert "长" * 31 not in response.text
    assert storage_bytes(app.state.projects.root) == before


@pytest.mark.parametrize("operation", ["edit", "handled", "delete", "approve"])
@pytest.mark.parametrize("broken", ["json", "missing", "symlink", "unknown_line"])
def test_bad_files_and_references_do_not_write(
    review2_http, storage_bytes, assert_failed_author_operation, edit_json, operation, broken
):
    app, client, pid, store, shot, values = review2_http
    path = store.path("n5/E01")
    if broken == "json":
        path.write_text("{损坏 /private/secret")
    elif broken == "missing":
        path.unlink()
    elif broken == "symlink":
        path.unlink()
        path.symlink_to(store.path("source"))
    else:
        edit_json(
            store,
            "n5/E01",
            lambda d: d["episode"]["scenes"][-1]["shots"][-1].update(line_ids=["不存在的行"]),
        )
    before = storage_bytes(app.state.projects.root)
    suffix = "approve" if operation == "approve" else f"shots/{shot.shot_id}/{operation}"
    response = client.post(
        f"/projects/{pid}/episodes/E01/{suffix}",
        **({"json": values} if operation == "edit" else {}),
    )
    assert response.status_code in (409, 422)
    assert "secret" not in response.text
    if broken == "unknown_line":
        issue = next(i for i in response.json()["issues"] if i["code"] == "unknown_line_id")
        assert issue["target"]["field"] == "lineIds"
    assert_failed_author_operation(
        app.state.projects.root, pid, before, expected=int(broken == "unknown_line")
    )


@pytest.mark.parametrize("operation", ["handled", "approve"])
def test_desktop_placeholder_and_needs_human_messages(
    review2_http, edit_json, storage_bytes, assert_failed_author_operation, operation
):
    app, client, pid, store, shot, _ = review2_http

    def change(d):
        s = next(
            s for sc in d["episode"]["scenes"] for s in sc["shots"] if s["shot_id"] == shot.shot_id
        )
        s.update(keyframe="【待人工补充】", status="needs_human")

    edit_json(store, "n5/E01", change)
    before = storage_bytes(app.state.projects.root)
    suffix = "approve" if operation == "approve" else f"shots/{shot.shot_id}/handled"
    response = client.post(f"/projects/{pid}/episodes/E01/{suffix}")
    assert response.status_code == 422
    issue = next(i for i in response.json()["issues"] if i["code"] == "placeholder")
    assert issue["message"] == "这里还是【待人工补充】，请补充内容后再确认"
    assert issue["target"]["field"] == "keyframe"
    if operation == "approve":
        issue = next(i for i in response.json()["issues"] if i["code"] == "needs_human")
        assert "标记为已处理" in issue["message"] and "status" not in issue["message"]
    assert_failed_author_operation(app.state.projects.root, pid, before)


@pytest.mark.parametrize("kind", ["missing", "duplicate", "extra", "bad_episode", "bad_shot"])
def test_request_errors_never_guess_target(review2_http, edit_json, storage_bytes, kind):
    app, client, pid, store, shot, values = review2_http
    eid, sid = "E01", shot.shot_id
    values["summary"] = ""
    if kind == "missing":
        sid = "E01-S99-K99"
    elif kind == "duplicate":
        edit_json(
            store,
            "n5/E01",
            lambda d: d["episode"]["scenes"][0]["shots"].append(
                next(
                    s
                    for sc in d["episode"]["scenes"]
                    for s in sc["shots"]
                    if s["shot_id"] == shot.shot_id
                )
            ),
        )
    elif kind == "extra":
        values.pop("summary")
        values["/private/secret"] = "sk-private"
    elif kind == "bad_episode":
        eid = "bad"
    else:
        sid = "bad"
    before = storage_bytes(app.state.projects.root)
    response = client.post(f"/projects/{pid}/episodes/{eid}/shots/{sid}/edit", json=values)
    assert response.status_code == 422
    assert "secret" not in response.text and "sk-private" not in response.text
    for issue in response.json()["issues"]:
        target = issue.get("target")
        if kind != "extra":
            assert target is None or target["section"] == "episode"
    assert storage_bytes(app.state.projects.root) == before


def test_new_unknown_character_rejection_keeps_shot_target(
    review2_http, storage_bytes, assert_failed_author_operation
):
    app, client, pid, _, shot, values = review2_http
    # 新增第二个角色，错误来自本次候选第二项，旧分镜没有这个下标。
    values["characters"].append(
        {"characterId": "C99", "expression": "自然", "posePosition": "左侧"}
    )
    before = storage_bytes(app.state.projects.root)
    response = client.post(f"/projects/{pid}/episodes/E01/shots/{shot.shot_id}/edit", json=values)
    assert response.status_code == 422
    issue = next(i for i in response.json()["issues"] if i["code"] == "unknown_character")
    assert issue["target"]["shotId"] == shot.shot_id and issue["target"]["field"] == "characters"
    assert_failed_author_operation(app.state.projects.root, pid, before)


@pytest.mark.parametrize("key", ["n4/E01", "n4/E02"])
@pytest.mark.parametrize("operation", ["edit", "approve"])
def test_mismatched_script_is_rejected_before_refresh(
    review2_http, edit_json, storage_bytes, key, operation
):
    app, client, pid, store, shot, values = review2_http
    edit_json(store, key, lambda d: d.update(episode_id="E99"))
    before = storage_bytes(app.state.projects.root)
    suffix = "approve" if operation == "approve" else f"shots/{shot.shot_id}/edit"
    response = client.post(
        f"/projects/{pid}/episodes/E01/{suffix}",
        **({"json": values} if operation == "edit" else {}),
    )
    assert response.status_code == 409
    assert response.json()["issues"][0]["code"] == "project_unreadable"
    assert response.json()["issues"][0]["target"] == {"section": "episode", "episodeId": "E01"}
    assert client.get(f"/projects/{pid}/episodes/E01").status_code == 409
    assert storage_bytes(app.state.projects.root) == before


def test_stale_approval_discards_state_and_missing_pristine_refuses(
    review2_http, edit_json, storage_bytes, assert_failed_author_operation
):
    app, client, pid, store, _, _ = review2_http
    edit_json(store, "n4/E01", lambda d: d["scenes"][0]["lines"][0].update(text="新的剧本内容"))
    before = storage_bytes(app.state.projects.root)
    response = client.post(f"/projects/{pid}/episodes/E01/approve")
    assert response.status_code == 422
    assert any(
        i["code"] == "stale" and i["target"] == {"section": "episode", "episodeId": "E01"}
        for i in response.json()["issues"]
    )
    assert_failed_author_operation(app.state.projects.root, pid, before)


def test_missing_pristine_can_read_but_cannot_approve(
    review2_http, storage_bytes, assert_failed_author_operation
):
    app, client, pid, store, _, _ = review2_http
    store.path("n5/E01.pristine").unlink()
    before = storage_bytes(app.state.projects.root)
    assert client.get(f"/projects/{pid}/episodes/E01").status_code == 200
    response = client.post(f"/projects/{pid}/episodes/E01/approve")
    assert response.status_code == 422
    assert any(i["code"] == "missing_artifact" for i in response.json()["issues"])
    assert_failed_author_operation(app.state.projects.root, pid, before)


def test_snapshot_uses_same_chinese_action_messages_and_cli_keeps_fields(
    review2_http, edit_json, source, config
):
    from novel2storyboard.pipeline.review import confirm_review2

    _, client, pid, store, shot, _ = review2_http

    def change(d):
        s = next(
            s for sc in d["episode"]["scenes"] for s in sc["shots"] if s["shot_id"] == shot.shot_id
        )
        s.update(keyframe="【待人工补充】", status="needs_human")

    edit_json(store, "n5/E01", change)
    snapshot = client.get(f"/projects/{pid}/episodes/E01").json()
    card = next(c for c in snapshot["shots"] if c["shot"]["shotId"] == shot.shot_id)
    assert "这里还是【待人工补充】，请补充内容后再确认" in card["issues"]
    assert any("标记为已处理" in issue for issue in card["issues"])
    core = confirm_review2(store, "E01", source, config)
    assert any("keyframe" in i.message for i in core.issues if i.code == "placeholder")
    assert any("status" in i.message for i in core.issues if i.code == "needs_human")


@pytest.mark.parametrize("operation", ["edit", "handled", "delete", "approve"])
def test_missing_project_and_invalid_route_ids_are_rejected(review2_http, storage_bytes, operation):
    from uuid import uuid4

    app, client, pid, _, shot, values = review2_http
    before = storage_bytes(app.state.projects.root)
    for project, eid, sid, status in (
        (str(uuid4()), "E01", shot.shot_id, 404),
        (pid, "bad", shot.shot_id, 422),
    ):
        suffix = "approve" if operation == "approve" else f"shots/{sid}/{operation}"
        response = client.post(
            f"/projects/{project}/episodes/{eid}/{suffix}",
            **({"json": values} if operation == "edit" else {}),
        )
        assert response.status_code == status
    assert storage_bytes(app.state.projects.root) == before


def test_delete_last_shot_rejection_leaves_whole_app_unchanged(
    review2_http, storage_bytes, assert_failed_author_operation, edit_json
):
    app, client, pid, store, shot, _ = review2_http

    def single(d):
        scene = next(
            sc
            for sc in d["episode"]["scenes"]
            if any(s["shot_id"] == shot.shot_id for s in sc["shots"])
        )
        scene["shots"] = [s for s in scene["shots"] if s["shot_id"] == shot.shot_id]
        d["episode"]["scenes"] = [scene]

    edit_json(store, "n5/E01", single)
    before = storage_bytes(app.state.projects.root)
    response = client.post(f"/projects/{pid}/episodes/E01/shots/{shot.shot_id}/delete")
    assert response.status_code == 422
    assert response.json()["issues"][0]["target"] == {"section": "episode", "episodeId": "E01"}
    assert_failed_author_operation(app.state.projects.root, pid, before)


def test_keep_rejects_unknown_line_reference(review2_http, edit_json):
    _, client, pid, store, _, _ = review2_http
    edit_json(
        store,
        "n5/E01",
        lambda d: d["episode"]["scenes"][0]["shots"][0].update(line_ids=["不存在的行"]),
    )
    before = store.state("n5/E01").input_fingerprint
    response = client.post(f"/projects/{pid}/artifacts/keep", json={"key": "n5/E01"})
    assert response.status_code == 409
    assert any(i["code"] == "unknown_line_id" for i in response.json()["issues"])
    assert store.state("n5/E01").input_fingerprint == before


@pytest.mark.parametrize("key", ["n5/E01", "n5/E01.pristine"])
def test_approval_rejects_episode_body_mismatch_without_writes(
    review2_http, edit_json, storage_bytes, assert_failed_author_operation, key
):
    app, client, pid, store, _, _ = review2_http

    def change(d):
        d["episode"]["episode_id"] = "E02"
        for scene in d["episode"]["scenes"]:
            scene["scene_id"] = scene["scene_id"].replace("E01", "E02")
            for shot in scene["shots"]:
                shot["shot_id"] = shot["shot_id"].replace("E01", "E02")

    edit_json(store, key, change)
    before = storage_bytes(app.state.projects.root)
    response = client.post(f"/projects/{pid}/episodes/E01/approve")
    assert response.status_code == 409
    assert response.json()["issues"][0]["target"] == {"section": "episode", "episodeId": "E01"}
    assert_failed_author_operation(app.state.projects.root, pid, before)
