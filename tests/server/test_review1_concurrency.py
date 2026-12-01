"""审核与参数、运行共用占用，读者不能看见半组文件或失败的缓存发布。"""

import shutil
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from novel2storyboard.server.models import AdaptationParameters
from novel2storyboard.server.project_access import EXAMPLE_ID


@pytest.mark.parametrize("holder", ["parameters", "run"])
def test_review1_writes_share_project_occupation(
    review1_http, review1_changes, storage_bytes, monkeypatch, holder
):
    from novel2storyboard.server import projects as project_module

    app, client, pid, store = review1_http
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
            for change in review1_changes:
                response = client.post(f"/projects/{pid}/review1/edit", json=change)
                assert response.status_code == 409
                assert response.json()["issues"][0]["code"] == "project_busy"
            response = client.post(f"/projects/{pid}/review1/approve")
            assert response.status_code == 409
            assert response.json()["issues"][0]["code"] == "project_busy"
            assert storage_bytes(store.root) == before
        finally:
            release.set()
        job.result(timeout=5)


def test_other_project_occupation_does_not_block_review(review1_http, review1_changes):
    app, client, pid, store = review1_http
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
            client.post(f"/projects/{other}/review1/edit", json=review1_changes[2]).status_code
            == 200
        )
        assert client.post(f"/projects/{other}/review1/approve").status_code == 200


def test_example_all_writes_are_rejected(review1_http, review1_changes, storage_bytes):
    app, client, _, _ = review1_http
    before = storage_bytes(app.state.projects.root)
    for change in [*review1_changes, None]:
        suffix = "edit" if change else "approve"
        response = client.post(
            f"/projects/{EXAMPLE_ID}/review1/{suffix}", **({"json": change} if change else {})
        )
        assert response.status_code == 403
        assert response.json()["issues"][0]["code"] == "read_only_example"
    assert storage_bytes(app.state.projects.root) == before


def test_concurrent_get_never_sees_half_published_delete(
    review1_http, review1_changes, monkeypatch
):
    from novel2storyboard.server import storage

    _, client, pid, store = review1_http
    old = client.get(f"/projects/{pid}/review1").json()
    entered, release, reading = Event(), Event(), Event()
    original = storage.atomic_write

    def block(path, body):
        original(path, body)
        if path == store.path("n1/ch01"):
            entered.set()
            assert release.wait(5)

    def read():
        reading.set()
        return client.get(f"/projects/{pid}/review1")

    monkeypatch.setattr(storage, "atomic_write", block)
    with ThreadPoolExecutor() as pool:
        writer = pool.submit(client.post, f"/projects/{pid}/review1/edit", json=review1_changes[1])
        try:
            assert entered.wait(3)
            reader = pool.submit(read)
            assert reading.wait(3)
        finally:
            release.set()
        saved = writer.result(timeout=5)
        response = reader.result(timeout=5)
    assert saved.status_code == response.status_code == 200
    assert response.json() in (old, saved.json())
    assert client.get(f"/projects/{pid}/review1").json() == saved.json()


@pytest.mark.parametrize("operation", ["edit", "approve"])
@pytest.mark.parametrize("failure", ["publish_locked", "_capture"])
def test_cache_publication_failure_does_not_reject_committed_write(
    review1_http, review1_changes, monkeypatch, operation, failure
):
    app, client, pid, _ = review1_http
    # 先建立旧缓存，再在整组提交后的发布边界故障。
    client.get(f"/projects/{pid}/review1")

    def fail(*args):
        raise RuntimeError("故意中断快照发布 /private/secret")

    with monkeypatch.context() as patch:
        patch.setattr(app.state.snapshots, failure, fail)
        response = client.post(
            f"/projects/{pid}/review1/{operation}",
            **({"json": review1_changes[2]} if operation == "edit" else {}),
        )
        assert response.status_code == 200
        assert app.state.snapshots._cache.get(pid) is None
    suffix = "review1" if operation == "edit" else "overview"
    assert client.get(f"/projects/{pid}/{suffix}").json() == response.json()


def test_bundle_failure_returns_storage_error_and_restores_all_files(
    review1_http, review1_changes, storage_bytes, monkeypatch
):
    from novel2storyboard.server import storage

    app, client, pid, _ = review1_http
    before = storage_bytes(app.state.projects.root)
    original, failed = storage.atomic_write, False

    def fail(path, body):
        nonlocal failed
        if path.name == "projects.json" and not failed:
            failed = True
            raise OSError("磁盘故障 /private/secret")
        original(path, body)

    monkeypatch.setattr(storage, "atomic_write", fail)
    response = client.post(f"/projects/{pid}/review1/edit", json=review1_changes[1])
    assert response.status_code == 500
    assert response.json()["issues"][0]["code"] == "storage_error"
    assert "secret" not in response.text
    after = storage_bytes(app.state.projects.root)
    assert {path: body for path, body in after.items() if path.parts[0] != "observations"} == before
    from novel2storyboard.observations.reader import read_events

    observed = read_events(app.state.projects.root, pid)
    assert observed.state == "ok"
    assert len(observed.events) == 2
    finished = [e for e in observed.events if e.event_type == "author_operation_finished"]
    assert len(finished) == 1 and finished[0].outcome == "failed"
    assert finished[0].has_content_change is None
