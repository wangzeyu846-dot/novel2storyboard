"""作品占用、完整快照与提交后的缓存故障。"""

import shutil
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from novel2storyboard.server.models import AdaptationParameters


@pytest.mark.parametrize("operation", ["edit", "handled", "delete", "approve"])
@pytest.mark.parametrize("guard", ["busy", "example", "auth", "extra"])
def test_four_writes_reject_without_changes(review2_http, storage_bytes, operation, guard):
    app, client, pid, _, shot, values = review2_http
    before = storage_bytes(app.state.projects.root)
    kwargs = {"json": values} if operation == "edit" else {}
    if guard == "example":
        pid = "example-webnovel"
    if guard == "auth":
        kwargs["headers"] = {"Authorization": "Bearer wrong"}
    if guard == "extra":
        kwargs["json"] = {"force": True}
    suffix = "approve" if operation == "approve" else f"shots/{shot.shot_id}/{operation}"
    url = f"/projects/{pid}/episodes/E01/{suffix}"
    if guard == "busy":
        with app.state.projects.access.write(pid):
            response = client.post(url, **kwargs)
    else:
        response = client.post(url, **kwargs)
    assert response.status_code == {"busy": 409, "example": 403, "auth": 401, "extra": 422}[guard]
    assert storage_bytes(app.state.projects.root) == before


@pytest.mark.parametrize("operation", ["edit", "approve"])
@pytest.mark.parametrize("failure", ["publish_locked", "_capture"])
def test_committed_write_survives_cache_failure(review2_http, monkeypatch, operation, failure):
    app, client, pid, _, shot, values = review2_http
    base = f"/projects/{pid}/episodes/E01"
    client.get(base)
    values["summary"] = "保存后缓存失败"

    def fail(*args):
        raise RuntimeError("模拟缓存故障")

    with monkeypatch.context() as patch:
        patch.setattr(app.state.snapshots, failure, fail)
        response = (
            client.post(f"{base}/shots/{shot.shot_id}/edit", json=values)
            if operation == "edit"
            else client.post(f"{base}/approve")
        )
        assert response.status_code == 200
        assert app.state.snapshots._cache.get(pid) is None
    assert client.get(base).json() == response.json()


def test_concurrent_get_sees_complete_snapshot(review2_http, monkeypatch):
    from novel2storyboard.server import storage

    _, client, pid, store, shot, values = review2_http
    base = f"/projects/{pid}/episodes/E01"
    old = client.get(base).json()
    entered, release = Event(), Event()
    original = storage.atomic_write

    def block(path, body):
        original(path, body)
        if path == store.path("n5/E01"):
            entered.set()
            assert release.wait(5)

    monkeypatch.setattr(storage, "atomic_write", block)
    values["summary"] = "并发保存的正文"
    with ThreadPoolExecutor() as pool:
        writer = pool.submit(client.post, f"{base}/shots/{shot.shot_id}/edit", json=values)
        try:
            assert entered.wait(3)
            reader = pool.submit(client.get, base)
        finally:
            release.set()
        saved, read = writer.result(timeout=5), reader.result(timeout=5)
    assert saved.status_code == read.status_code == 200
    assert read.json() in (old, saved.json())


def test_bundle_failure_rolls_back_review2(review2_http, storage_bytes, monkeypatch):
    from novel2storyboard.server import storage

    app, client, pid, _, shot, values = review2_http
    before = storage_bytes(app.state.projects.root)
    original, failed = storage.atomic_write, False

    def fail(path, body):
        nonlocal failed
        if path.name == "projects.json" and not failed:
            failed = True
            raise OSError("故意中断")
        original(path, body)

    monkeypatch.setattr(storage, "atomic_write", fail)
    values["summary"] = "应该回滚"
    response = client.post(f"/projects/{pid}/episodes/E01/shots/{shot.shot_id}/edit", json=values)
    assert response.status_code == 500
    assert response.json()["issues"][0]["code"] == "storage_error"
    after = storage_bytes(app.state.projects.root)
    assert {path: body for path, body in after.items() if path.parts[0] != "observations"} == before
    from novel2storyboard.observations.reader import read_events

    observed = read_events(app.state.projects.root, pid)
    assert observed.state == "ok"
    assert len(observed.events) == 2
    finished = [e for e in observed.events if e.event_type == "author_operation_finished"]
    assert len(finished) == 1 and finished[0].outcome == "failed"
    assert finished[0].has_content_change is None


@pytest.mark.parametrize("holder", ["parameters", "run"])
def test_review2_writes_share_project_occupation(review2_http, storage_bytes, monkeypatch, holder):
    from novel2storyboard.server import projects as project_module

    app, client, pid, store, shot, values = review2_http
    projects = app.state.projects
    entered, release = Event(), Event()
    original = project_module.write_bundle

    def blocked(root, changes):
        entered.set()
        assert release.wait(5)
        original(root, changes)

    def hold():
        if holder == "parameters":
            projects.update_parameters(pid, AdaptationParameters(style_note="修改参数"))
        else:
            quotes = app.state.quotes
            quotes.available_keys = frozenset({"DEEPSEEK_API_KEY"})
            quote = quotes.estimate(pid, {"action": "rerun", "key": "n1/ch01"})
            with quotes.validate(quote.quote_id, pid, quote.request, force=True):
                entered.set()
                assert release.wait(5)

    if holder == "parameters":
        monkeypatch.setattr(project_module, "write_bundle", blocked)
    with ThreadPoolExecutor() as pool:
        job = pool.submit(hold)
        try:
            assert entered.wait(3)
            before = storage_bytes(store.root)
            for operation in ("edit", "handled", "delete", "approve"):
                suffix = (
                    "approve" if operation == "approve" else f"shots/{shot.shot_id}/{operation}"
                )
                response = client.post(
                    f"/projects/{pid}/episodes/E01/{suffix}",
                    **({"json": values} if operation == "edit" else {}),
                )
                assert response.status_code == 409
                assert response.json()["issues"][0]["code"] == "project_busy"
            assert storage_bytes(store.root) == before
        finally:
            release.set()
        job.result(timeout=5)


def test_other_project_occupation_does_not_block_review2(review2_http):
    app, client, pid, store, shot, values = review2_http
    projects = app.state.projects
    other = projects.create(
        "另一个作品", projects.preview("另一段原文").preview_id, AdaptationParameters()
    ).project_id
    shutil.copytree(
        store.root,
        projects.root / "projects" / other,
        dirs_exist_ok=True,
        ignore=shutil.ignore_patterns("project.json"),
    )
    with projects.access.write(pid):
        assert (
            client.post(
                f"/projects/{other}/episodes/E01/shots/{shot.shot_id}/edit", json=values
            ).status_code
            == 200
        )
        assert client.post(f"/projects/{other}/episodes/E01/approve").status_code == 200
