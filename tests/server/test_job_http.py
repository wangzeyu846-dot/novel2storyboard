"""HTTP 验证固定请求、认证及真实核心线程不会阻塞读取。"""

from pathlib import Path
from threading import Event

from starlette.testclient import TestClient

from novel2storyboard.pipeline.llm import FakeLLM
from novel2storyboard.server.app import create_app

CONFIG = Path(__file__).parents[2] / "n2s.example.toml"


def test_http_start_query_sse_cancel_and_health(tmp_path, full_replies):
    entered, release = Event(), Event()
    llm = FakeLLM(full_replies())
    original = llm.complete

    def block(node, messages):
        entered.set()
        assert release.wait(5)
        return original(node, messages)

    llm.complete = block
    app = create_app(
        "fake-token",
        app_data_dir=tmp_path,
        default_config_path=CONFIG,
        available_keys=frozenset({"DEEPSEEK_API_KEY"}),
        client_factory=lambda cfg: llm,
    )
    with TestClient(app) as client:
        assert client.get("/jobs/unknown").status_code == 401
        client.headers["Authorization"] = "Bearer fake-token"
        preview = client.post(
            "/imports/preview",
            json={"text": (CONFIG.parent / "tests/fixtures/pipeline/novel_3ch.txt").read_text()},
        ).json()
        project = client.post(
            "/projects", json={"name": "测试", "previewId": preview["previewId"], "parameters": {}}
        ).json()
        pid = project["projectId"]
        quote = client.post(f"/projects/{pid}/estimate", json={"action": "run"}).json()
        path = f"/projects/{pid}/jobs"
        body = {"quoteId": quote["quoteId"], "requestId": "http-one", "force": False}
        assert client.post(path, json={**body, "maxCostYuan": 0}).status_code == 422
        assert client.post(path, json={**body, "action": "run"}).status_code == 422
        # 启动请求与查证请求可能抵达顺序相反。查无记录后，迟到的旧确认必须零调用。
        unused = client.post(f"/projects/{pid}/estimate", json={"action": "run"}).json()
        lost = {**body, "quoteId": unused["quoteId"], "requestId": "另一份确认"}
        check = client.post(f"{path}/resolve", json=lost)
        assert check.status_code == 409 and check.json()["issues"][0]["code"] == "job_not_started"
        assert client.post(path, json=lost).json()["issues"][0]["code"] == "quote_changed"
        assert not llm.calls
        response = client.post(path, json=body)
        assert response.status_code == 200
        jid = response.json()["jobId"]
        try:
            assert entered.wait(2)
            assert client.get("/health").json() == {"status": "ok"}
            assert client.get("/projects").status_code == 200
            assert client.get(f"/jobs/{jid}").json()["state"] == "running"
            assert client.post(f"{path}/resolve", json=body).json()["jobId"] == jid
            conflict = client.post(f"{path}/resolve", json={**body, "force": True})
            assert conflict.json()["issues"][0]["code"] == "request_conflict"
            assert client.post(path, json=body).json()["jobId"] == jid
            assert client.post(f"/jobs/{jid}/cancel").json()["state"] == "stop_requested"
        finally:
            release.set()
        assert app.state.jobs.wait(jid).state == "cancelled"
        assert client.post(f"{path}/resolve", json=body).json()["state"] == "cancelled"
        events = client.get(f"/jobs/{jid}/events?afterSeq=0")
        assert events.headers["content-type"].startswith("text/event-stream")
        assert '"type":"start"' in events.text and '"type":"cancelled"' in events.text
        assert client.get(f"/jobs/{jid}/events?afterSeq=-1").status_code == 422
        assert client.get("/jobs/unknown/events").status_code == 404
        assert len(llm.calls) == 1


def test_keep_validates_exact_key_and_shares_project_write_lock(tmp_path, finished):
    import shutil

    from novel2storyboard.server.models import AdaptationParameters

    app = create_app("fake-token", app_data_dir=tmp_path / "app", default_config_path=CONFIG)
    projects = app.state.projects
    pid = projects.create(
        "保留测试", projects.preview("原文").preview_id, AdaptationParameters()
    ).project_id
    shutil.copytree(finished[0].root, projects.root / "projects" / pid, dirs_exist_ok=True)
    with TestClient(app) as client:
        client.headers["Authorization"] = "Bearer fake-token"
        path = f"/projects/{pid}/artifacts/keep"
        assert client.post(path, json={"key": "n4/E01/../../source"}).status_code == 422
        with projects.access.write(pid):
            assert client.post(path, json={"key": "n4/E01"}).status_code == 409
        assert client.post(path, json={"key": "n4/E01"}).status_code == 200
        assert (
            client.post(
                "/projects/example-webnovel/artifacts/keep", json={"key": "n4/E01"}
            ).status_code
            == 403
        )
