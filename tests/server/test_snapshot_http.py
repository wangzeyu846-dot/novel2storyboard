"""六项读取接口使用真实临时产物，不创建模型客户端。"""

import json
import shutil
from pathlib import Path
from threading import Event

import pytest
from starlette.testclient import TestClient

from novel2storyboard.pipeline.episode_io import load_episode
from novel2storyboard.pipeline.llm import FakeLLM
from novel2storyboard.pipeline.store import RunStore, Status, board_key
from novel2storyboard.server.app import create_app
from novel2storyboard.server.models import AdaptationParameters

ROOT = Path(__file__).parents[2]


@pytest.fixture
def snapshot_app(tmp_path, finished):
    app = create_app(
        "test-token", app_data_dir=tmp_path / "app", default_config_path=ROOT / "n2s.example.toml"
    )
    projects = app.state.projects
    pid = projects.create(
        "测试", projects.preview("原文").preview_id, AdaptationParameters()
    ).project_id
    shutil.copytree(finished[0].root, projects.root / "projects" / pid, dirs_exist_ok=True)
    return app, pid


def test_read_routes_keep_contract_and_seven_steps(snapshot_app):
    app, pid = snapshot_app
    with TestClient(app) as client:
        assert client.get(f"/projects/{pid}/overview").status_code == 401
        client.headers["Authorization"] = "Bearer test-token"
        overview = client.get(f"/projects/{pid}/overview")
        assert overview.status_code == 200
        data = overview.json()
        assert [step["id"] for step in data["steps"]] == [
            "n1",
            "n2",
            "n3",
            "review1",
            "n4",
            "n5",
            "review2",
        ]
        assert len(data["steps"][4]["unitKeys"]) == 2
        assert data["project"]["costSource"] == "recorded"
        assert client.get(f"/projects/{pid}/source").json()["chapters"][0]["paragraphs"]
        review = client.get(f"/projects/{pid}/review1").json()
        assert not review["readOnly"] and review["characters"] and review["episodes"]
        board = client.get(f"/projects/{pid}/episodes/E01").json()
        assert board["available"] and not board["readOnly"]
        assert board["shots"][0]["trace"]["lines"]
        assert "shotId" in board["shots"][0]["shot"]
        script = client.get(f"/projects/{pid}/episodes/E01/script").json()
        assert script["available"] and script["script"]["episodeId"] == "E01"
        assert client.get(f"/projects/{pid}/episodes/invalid/script").status_code == 422


def test_new_project_returns_pending_and_unavailable(tmp_path):
    app = create_app("token", app_data_dir=tmp_path, default_config_path=ROOT / "n2s.example.toml")
    p = app.state.projects
    pid = p.create("新作品", p.preview("原文").preview_id, AdaptationParameters()).project_id
    with TestClient(app, headers={"Authorization": "Bearer token"}) as client:
        overview = client.get(f"/projects/{pid}/overview").json()
        assert len(overview["steps"]) == 7 and overview["steps"][0]["status"] == "pending"
        # 页面用 canRun 打开免费报价，缺密钥只能在报价中阻止开始付费。
        assert overview["canRun"]
        assert client.get(f"/projects/{pid}/review1").json()["chapters"] == []
        assert client.get(f"/projects/{pid}/episodes/E01").json()["available"] is False
        assert client.get(f"/projects/{pid}/episodes/E01/script").json()["available"] is False


def test_draft_names_are_unavailable_in_episode_and_script(tmp_path, staged_store):
    app = create_app("token", app_data_dir=tmp_path, default_config_path=ROOT / "n2s.example.toml")
    projects = app.state.projects
    pid = projects.create(
        "待审核", projects.preview("原文").preview_id, AdaptationParameters()
    ).project_id
    shutil.copytree(staged_store.root, projects.root / "projects" / pid, dirs_exist_ok=True)
    with TestClient(app, headers={"Authorization": "Bearer token"}) as client:
        assert client.get(f"/projects/{pid}/review1").json()["characters"]
        for suffix in ("episodes/E01", "episodes/E01/script"):
            response = client.get(f"/projects/{pid}/{suffix}")
            assert response.status_code == 200
            data = response.json()
            assert data["available"] is False and data["message"]
            assert "characterNames" not in data


def test_overview_exposes_each_boards_degraded_and_stale_state(snapshot_app, edit_json):
    app, pid = snapshot_app
    store = RunStore(app.state.projects.root / "projects" / pid)
    key = board_key("E01")
    fingerprint = store.state(key).input_fingerprint
    assert fingerprint
    store.write(
        key,
        load_episode(store, key),
        input_fingerprint=fingerprint,
        status=Status.AWAITING_REVIEW,
        degraded=True,
    )
    edit_json(store, "n4/E02", lambda d: d["scenes"][0].update(summary="作者改过的概要"))
    with TestClient(app, headers={"Authorization": "Bearer test-token"}) as client:
        response = client.get(f"/projects/{pid}/overview")
        assert response.status_code == 200
        units = {u["key"]: u for u in response.json()["units"]}
        assert units[key]["degraded"] and units[key]["staleReason"] is None
        other = units[board_key("E02")]
        assert not other["degraded"] and other["staleReason"]


def test_snapshots_use_confirmed_names_and_supply_crowd_for_older_projects(snapshot_app):
    app, pid = snapshot_app
    bible_path = app.state.projects.root / "projects" / pid / "review1/bible.json"
    bible = json.loads(bible_path.read_bytes())
    bible["characters"] = [c for c in bible["characters"] if c["character_id"] != "C00"]
    bible["characters"][0]["name"] = "作者确认的名字"
    bible["characters"].append(dict(bible["characters"][0], character_id="message", name="Alice"))
    bible_path.write_text(json.dumps(bible, ensure_ascii=False), encoding="utf-8")
    expected = {c["character_id"]: c["name"] for c in bible["characters"]}
    expected["C00"] = "路人"
    with TestClient(app, headers={"Authorization": "Bearer test-token"}) as client:
        for suffix in ("episodes/E01", "episodes/E01/script"):
            response = client.get(f"/projects/{pid}/{suffix}")
            assert response.status_code == 200
            assert response.json()["characterNames"] == expected


@pytest.mark.parametrize(
    "filename", ["project.json", "source.json", "state.json", "review1/plan.json"]
)
def test_bad_project_reading_is_safe_and_other_projects_work(snapshot_app, filename):
    app, pid = snapshot_app
    projects = app.state.projects
    other = projects.create(
        "正常", projects.preview("原文").preview_id, AdaptationParameters()
    ).project_id
    (projects.root / "projects" / pid / filename).write_text("损坏 /private/secret")
    with TestClient(app, headers={"Authorization": "Bearer test-token"}) as client:
        for suffix in ("overview", "source", "review1", "episodes/E01", "episodes/E01/script"):
            response = client.get(f"/projects/{pid}/{suffix}")
            assert response.status_code == 409
            assert response.json()["issues"][0]["code"] == "project_unreadable"
            assert "secret" not in response.text and str(projects.root) not in response.text
        assert client.get(f"/projects/{other}/overview").status_code == 200


def test_broken_chapter_preserves_other_review_cards(snapshot_app):
    app, pid = snapshot_app
    path = app.state.projects.root / "projects" / pid / "n1/ch02.json"
    path.write_text("{坏了 /private/secret")
    with TestClient(app, headers={"Authorization": "Bearer test-token"}) as client:
        response = client.get(f"/projects/{pid}/review1")
        assert response.status_code == 200
        data = response.json()
        assert [chapter["chapter"] for chapter in data["chapters"]] == [1, 3]
        assert any(issue["where"] == "n1/ch02" for issue in data["issues"])
        assert "secret" not in response.text


@pytest.mark.parametrize("key", ["n4/E01", "n5/E01"])
def test_missing_generated_artifact_is_not_reported_as_pending(snapshot_app, key):
    app, pid = snapshot_app
    (app.state.projects.root / "projects" / pid / f"{key}.json").unlink()
    with TestClient(app, headers={"Authorization": "Bearer test-token"}) as client:
        for suffix in ("overview", "episodes/E01", "episodes/E01/script"):
            response = client.get(f"/projects/{pid}/{suffix}")
            assert response.status_code == 409
            assert response.json()["issues"][0]["code"] == "project_unreadable"


def test_changed_draft_adds_episode_without_hiding_old_artifacts(snapshot_app):
    app, pid = snapshot_app
    path = app.state.projects.root / "projects" / pid / "n3/plan_draft.json"
    data = json.loads(path.read_text())
    extra = dict(data["episodes"][0], episode_id="E03")
    data["episodes"].append(extra)
    path.write_text(json.dumps(data, ensure_ascii=False))
    with TestClient(app, headers={"Authorization": "Bearer test-token"}) as client:
        overview = client.get(f"/projects/{pid}/overview").json()
        assert "n4/E03" in overview["steps"][4]["unitKeys"]
        for suffix in ("episodes/E03", "episodes/E03/script"):
            response = client.get(f"/projects/{pid}/{suffix}")
            assert response.status_code == 200
            assert not response.json()["available"]
        # 旧内容仍可查看，过期原因由概览显示，不伪装已重新确认。
        assert client.get(f"/projects/{pid}/episodes/E01").json()["available"]
        assert any(u["staleReason"] for u in overview["units"] if u["key"] == "review1")


def test_invalid_draft_identifier_is_fixed_error_not_500(snapshot_app):
    app, pid = snapshot_app
    path = app.state.projects.root / "projects" / pid / "n3/plan_draft.json"
    data = json.loads(path.read_text())
    data["episodes"][0]["episode_id"] = "bad"
    path.write_text(json.dumps(data, ensure_ascii=False))
    with TestClient(app, headers={"Authorization": "Bearer test-token"}) as client:
        response = client.get(f"/projects/{pid}/overview")
        assert response.status_code == 409
        assert response.json()["issues"][0]["code"] == "project_unreadable"


def test_removed_project_drops_cached_content(snapshot_app):
    app, pid = snapshot_app
    app.state.snapshots.source(pid)
    assert pid in app.state.snapshots._cache
    app.state.projects.remove(pid)
    assert pid not in app.state.snapshots._cache


def test_running_reads_last_complete_data_and_overlays_progress(tmp_path, full_replies):
    entered, release = Event(), Event()
    llm = FakeLLM(full_replies())
    original = llm.complete

    def block(node, messages):
        entered.set()
        assert release.wait(5)
        return original(node, messages)

    llm.complete = block
    app = create_app(
        "token",
        app_data_dir=tmp_path,
        default_config_path=ROOT / "n2s.example.toml",
        available_keys=frozenset({"DEEPSEEK_API_KEY"}),
        client_factory=lambda cfg: llm,
    )
    p = app.state.projects
    pid = p.create(
        "运行",
        p.preview((ROOT / "tests/fixtures/pipeline/novel_3ch.txt").read_text()).preview_id,
        AdaptationParameters(),
    ).project_id
    q = app.state.quotes.estimate(pid, {"action": "run"})
    # 没有预先读取快照：开始之前必须自动保存完整数据。
    with TestClient(app, headers={"Authorization": "Bearer token"}) as client:
        response = client.post(
            f"/projects/{pid}/jobs",
            json={"quoteId": q.quote_id, "requestId": "读运行快照", "force": False},
        )
        jid = response.json()["jobId"]
        try:
            assert entered.wait(2)
            data = client.get(f"/projects/{pid}/overview").json()
            assert (
                data["activeJobId"] == jid and not data["canEditParameters"] and not data["canRun"]
            )
            assert data["steps"][0]["status"] == "running"
            assert client.get(f"/projects/{pid}/source").status_code == 200
            assert client.get(f"/projects/{pid}/review1").json()["chapters"] == []
            client.post(f"/jobs/{jid}/cancel")
        finally:
            release.set()
        assert app.state.jobs.wait(jid).state == "cancelled"
        assert len(client.get(f"/projects/{pid}/review1").json()["chapters"]) == 1
