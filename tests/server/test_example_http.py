"""随包例子通过真实 HTTP 合同浏览，任何写操作都不能碰安装资源。"""

import hashlib
import socket
from pathlib import Path

from starlette.testclient import TestClient

from novel2storyboard.pipeline.llm import FakeLLM
from novel2storyboard.server.app import create_app

ROOT = Path(__file__).parents[2]
EXAMPLE = ROOT / "desktop/packaging/examples/webnovel"


def hashes():
    return {
        p.relative_to(EXAMPLE).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in EXAMPLE.rglob("*")
        if p.is_file()
    }


def test_example_http_reads_and_rejects_every_write_without_network(tmp_path, monkeypatch):
    def no_network(*args, **kwargs):
        raise AssertionError("浏览示例不能联网")

    monkeypatch.setattr(socket.socket, "connect", no_network)
    fake = FakeLLM({})
    app = create_app(
        "token",
        app_data_dir=tmp_path,
        default_config_path=ROOT / "n2s.example.toml",
        example_dir=EXAMPLE,
        client_factory=lambda cfg: fake,
    )
    before = hashes()
    prefix = "/projects/example-webnovel"
    with TestClient(app, headers={"Authorization": "Bearer token"}) as client:
        projects = client.get("/projects").json()
        assert len(projects) == 1 and projects[0]["readOnly"]
        overview = client.get("/examples/webnovel").json()
        assert not overview["canRun"] and not overview["canEditParameters"]
        assert overview["project"]["spentYuan"] is None
        assert overview["project"]["costSource"] == "unavailable"
        assert len(overview["steps"]) == 7
        assert any(u["key"] == "n5/E03" and u["degraded"] for u in overview["units"])
        for suffix in ("overview", "source", "review1", "parameters"):
            assert client.get(f"{prefix}/{suffix}").status_code == 200
        for episode in ("E01", "E02", "E03"):
            for suffix in (f"episodes/{episode}", f"episodes/{episode}/script"):
                response = client.get(f"{prefix}/{suffix}")
                assert response.status_code == 200 and response.json()["available"]
                names = response.json()["characterNames"]
                assert (
                    names["C00"] == "路人" and names["C01"] == "沈砚" and names["C03"] == "邓卫国"
                )
        shots = client.get(f"{prefix}/episodes/E01").json()["shots"]
        assert [(card["sceneNo"], card["shot"]["order"]) for card in shots] == [
            (scene, order)
            for scene, count in enumerate((10, 14, 5), start=1)
            for order in range(1, count + 1)
        ]
        for suffix in ("episodes/E04", "episodes/E04/script"):
            response = client.get(f"{prefix}/{suffix}")
            assert not response.json()["available"]
            assert "示例未收录" in response.json()["message"]
        parameters = client.get(f"{prefix}/parameters").json()
        responses = [
            client.post(f"{prefix}/estimate", json={"action": "run"}),
            client.post(f"{prefix}/estimate", json={"action": "rerun", "key": "n5/E01"}),
            client.post(
                f"{prefix}/jobs",
                json={"quoteId": "虚构报价", "requestId": "示例测试", "force": True},
            ),
            client.post(f"{prefix}/artifacts/keep", json={"key": "n5/E01"}),
            client.put(f"{prefix}/parameters", json=parameters),
            client.delete(prefix),
        ]
        assert all(response.status_code == 403 for response in responses)
        assert all(
            response.json()["issues"][0]["code"] == "read_only_example" for response in responses
        )
    assert not fake.calls
    assert not app.state.jobs.store.records
    assert hashes() == before
