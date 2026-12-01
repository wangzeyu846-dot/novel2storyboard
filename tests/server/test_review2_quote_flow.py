"""审核、报价和覆盖授权仍由核心指纹绑定。"""

import pytest


def test_cannot_start_still_returns_chinese_human_changes(review2_http):
    app, client, pid, _, shot, values = review2_http
    values["summary"] = "缺密钥也应能核对的修改"
    assert (
        client.post(
            f"/projects/{pid}/episodes/E01/shots/{shot.shot_id}/edit", json=values
        ).status_code
        == 200
    )
    app.state.quotes.available_keys = frozenset()
    result = client.post(
        f"/projects/{pid}/estimate", json={"action": "rerun", "key": "n5/E01"}
    ).json()
    assert not result["canStart"] and result["blockedIssues"]
    assert "第 1 场 · 镜 02" in result["humanChanges"]
    assert all("E01-S" not in item for item in result["humanChanges"])


@pytest.mark.parametrize("operation", ["edit", "delete"])
def test_episode_edit_invalidates_old_rerun_quote(review2_http, storage_bytes, operation):
    app, client, pid, store, shot, values = review2_http
    app.state.quotes.available_keys = frozenset({"DEEPSEEK_API_KEY"})
    request = {"action": "rerun", "key": "n5/E01"}
    old = client.post(f"/projects/{pid}/estimate", json=request).json()
    values["summary"] = "触发报价失效"
    response = client.post(
        f"/projects/{pid}/episodes/E01/shots/{shot.shot_id}/{operation}",
        **({"json": values} if operation == "edit" else {}),
    )
    assert response.status_code == 200
    before = storage_bytes(store.root / "calls")
    refused = client.post(
        f"/projects/{pid}/jobs",
        json={"quoteId": old["quoteId"], "requestId": "旧报价", "force": True},
    )
    assert refused.status_code == 409 and refused.json()["issues"][0]["code"] == "quote_changed"
    quote = client.post(f"/projects/{pid}/estimate", json=request).json()
    assert quote["humanChanges"] and all("E01-S" not in x for x in quote["humanChanges"])
    assert any("第 1 场 · 镜 02" in x for x in quote["humanChanges"])
    refused = client.post(
        f"/projects/{pid}/jobs",
        json={"quoteId": quote["quoteId"], "requestId": "未确认覆盖", "force": False},
    )
    assert refused.status_code == 409 and refused.json()["issues"][0]["code"] == "human_changes"
    with app.state.quotes.validate(quote["quoteId"], pid, request, force=True) as confirmed:
        assert confirmed.quote.human_changes == quote["humanChanges"]
    assert storage_bytes(store.root / "calls") == before


def test_episode_approval_updates_overview_and_next_quote(review2_http):
    _, client, pid, _, _, _ = review2_http
    assert client.post(f"/projects/{pid}/episodes/E01/approve").status_code == 200
    units = {u["key"]: u for u in client.get(f"/projects/{pid}/overview").json()["units"]}
    assert units["review2/E01"]["status"] == "approved"
    assert units["review2/E02"]["status"] == "awaiting_review"
    quote = client.post(f"/projects/{pid}/estimate", json={"action": "run"}).json()
    assert quote["calls"] == 0 and any(
        i["code"] == "nothing_to_run" for i in quote["blockedIssues"]
    )


@pytest.mark.parametrize("key", ["n5/E01", "n5/E01.pristine"])
def test_same_chinese_label_cannot_reuse_changed_quote(review2_http, edit_json, key):
    app, client, pid, store, shot, values = review2_http
    app.state.quotes.available_keys = frozenset({"DEEPSEEK_API_KEY"})
    values["summary"] = "改过的镜头"
    assert (
        client.post(
            f"/projects/{pid}/episodes/E01/shots/{shot.shot_id}/edit", json=values
        ).status_code
        == 200
    )
    request = {"action": "rerun", "key": "n5/E01"}
    old = client.post(f"/projects/{pid}/estimate", json=request).json()

    def change(d):
        s = next(
            s for sc in d["episode"]["scenes"] for s in sc["shots"] if s["shot_id"] == shot.shot_id
        )
        s.update(action="变化但镜号不变")

    edit_json(store, key, change)
    new = client.post(f"/projects/{pid}/estimate", json=request).json()
    assert new["humanChanges"] == old["humanChanges"]
    response = client.post(
        f"/projects/{pid}/jobs",
        json={"quoteId": old["quoteId"], "requestId": "标签相同", "force": True},
    )
    assert response.status_code == 409 and response.json()["issues"][0]["code"] == "quote_changed"


def test_missing_next_episode_quote_only_reports_missing_units(review2_http):
    from novel2storyboard.pipeline.store import Status

    _, client, pid, store, _, _ = review2_http
    for key in ("n4/E02", "n5/E02"):
        store.path(key).unlink()
        store.set_status(key, Status.FAILED)
    assert client.post(f"/projects/{pid}/episodes/E01/approve").status_code == 200
    quote = client.post(f"/projects/{pid}/estimate", json={"action": "run"}).json()
    assert quote["scope"] == "review2" and quote["calls"] == 2
    assert {line["node"] for line in quote["lines"]} == {"n4", "n5"}


def test_rerun_keeps_quote_force_and_human_changes_binding(review2_http, reply_text, storage_bytes):
    from novel2storyboard.pipeline.llm import FakeLLM
    from novel2storyboard.pipeline.store import RunStore

    app, client, pid, store, shot, values = review2_http
    app.state.quotes.available_keys = frozenset({"DEEPSEEK_API_KEY"})
    values["summary"] = "作者改过，需确认覆盖"
    assert (
        client.post(
            f"/projects/{pid}/episodes/E01/shots/{shot.shot_id}/edit", json=values
        ).status_code
        == 200
    )
    quote = client.post(
        f"/projects/{pid}/estimate", json={"action": "rerun", "key": "n5/E01"}
    ).json()
    fake = FakeLLM({"n5": [reply_text("n5_E01")]})
    app.state.jobs.client_factory = lambda _: fake
    before = storage_bytes(store.root)
    payload = {"quoteId": quote["quoteId"], "requestId": "确认覆盖", "force": True}
    started = client.post(f"/projects/{pid}/jobs", json=payload)
    assert started.status_code == 200
    result = app.state.jobs.wait(started.json()["jobId"], timeout=5)
    assert result.state == "finished" and result.ran == ["n5/E01"]
    assert len(fake.calls) == 1
    assert client.post(f"/projects/{pid}/jobs", json=payload).json()["jobId"] == result.job_id
    assert len(fake.calls) == 1
    after = storage_bytes(store.root)
    for path, body in before.items():
        if str(path).startswith(("n4/", "n5/E02")):
            assert after[path] == body
    assert RunStore(store.root).state("n5/E01").status.value == "awaiting_review"


def test_mixed_script_board_quote_disambiguates_episode(review2_http):
    from novel2storyboard.pipeline.store import Status

    _, client, pid, store, shot, values = review2_http
    values["summary"] = "跨集报价中的人工修改"
    assert (
        client.post(
            f"/projects/{pid}/episodes/E01/shots/{shot.shot_id}/edit", json=values
        ).status_code
        == 200
    )
    store.set_status("n5/E01", Status.FAILED)
    store.path("n4/E02").unlink()
    store.set_status("n4/E02", Status.FAILED)
    quote = client.post(f"/projects/{pid}/estimate", json={"action": "run"}).json()
    assert "第 1 集 · 第 1 场 · 镜 02" in quote["humanChanges"]
