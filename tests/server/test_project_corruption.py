"""一部作品损坏时，书架、其他作品及仅移除索引的操作仍可使用。"""

import shutil
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from novel2storyboard.server.app import create_app
from novel2storyboard.server.models import AdaptationParameters
from novel2storyboard.server.projects import ProjectService

CONFIG = Path(__file__).parents[2] / "n2s.example.toml"


@pytest.fixture
def shelf(tmp_path):
    service = ProjectService(tmp_path / "应用数据", CONFIG)
    preview = service.preview("第一章 雨夜\n有人敲响房门。")
    healthy, damaged = [
        service.create(name, preview.preview_id, AdaptationParameters())
        for name in ("正常作品", "待修复作品")
    ]
    return service, healthy, damaged


def damage(service, project_id, kind):
    directory = service.root / "projects" / project_id
    if kind == "invalid_metadata":
        (directory / "project.json").write_text('{"损坏内容":', encoding="utf-8")
    elif kind == "invalid_state":
        (directory / "state.json").write_text("[]", encoding="utf-8")
    elif kind == "invalid_config":
        (directory / "n2s.toml").write_text("[损坏配置", encoding="utf-8")
    elif kind == "missing_directory":
        shutil.rmtree(directory)
    else:
        (directory / kind).unlink()


def assert_isolated(projects, healthy, damaged):
    by_id = {project.project_id: project for project in projects}
    assert len(by_id) == 2
    assert by_id[healthy.project_id] == healthy
    failed = by_id[damaged.project_id].model_dump(mode="json")
    assert failed == {
        "projectId": damaged.project_id,
        "name": "待修复作品",
        "isExample": False,
        "readOnly": False,
        "chapterCount": 0,
        "episodeCount": None,
        "stage": "failed",
        "stageLabel": "作品数据无法读取",
        "spentYuan": None,
        "costSource": "unavailable",
        "updatedAt": damaged.updated_at,
    }


@pytest.mark.parametrize(
    "kind",
    [
        "invalid_metadata",
        "invalid_state",
        "invalid_config",
        "missing_directory",
        "project.json",
        "source.json",
        "settings.json",
        "n2s.toml",
        "state.json",
    ],
)
def test_startup_isolates_unreadable_project(shelf, kind):
    service, healthy, damaged = shelf
    damage(service, damaged.project_id, kind)
    app = create_app("test-token", app_data_dir=service.root, default_config_path=CONFIG)
    with TestClient(app, headers={"Authorization": "Bearer test-token"}) as client:
        assert client.get("/health").status_code == 200
        assert_isolated(app.state.projects.list(), healthy, damaged)
        assert client.get(f"/projects/{healthy.project_id}/parameters").status_code == 200


@pytest.mark.parametrize("kind", ["invalid_metadata", "source.json"])
def test_list_isolates_project_damaged_after_startup(shelf, kind):
    service, healthy, damaged = shelf
    damage(service, damaged.project_id, kind)
    assert_isolated(service.list(), healthy, damaged)
    assert service.parameters(healthy.project_id) == AdaptationParameters()
    # 已知坏数据不能在繁忙时退回到损坏前缓存，伪装成正常作品。
    with service.access.write(damaged.project_id):
        assert_isolated(service.list(), healthy, damaged)


@pytest.mark.parametrize("kind", ["invalid_metadata", "missing_directory"])
def test_remove_damaged_project_after_restart_keeps_remaining_files(shelf, kind):
    service, healthy, damaged = shelf
    damage(service, damaged.project_id, kind)
    before = {p: p.read_bytes() for p in (service.root / "projects").rglob("*") if p.is_file()}
    app = create_app("test-token", app_data_dir=service.root, default_config_path=CONFIG)
    with TestClient(app, headers={"Authorization": "Bearer test-token"}) as client:
        result = client.delete(f"/projects/{damaged.project_id}")
        assert result.status_code == 200
        assert result.json() == {"removed": True, "message": "文件仍保留在应用数据目录。"}
        assert client.delete(f"/projects/{damaged.project_id}").json()["removed"] is False
        assert client.get("/projects").json() == [healthy.model_dump(mode="json")]
    assert {
        p: p.read_bytes() for p in (service.root / "projects").rglob("*") if p.is_file()
    } == before


@pytest.mark.parametrize("kind", ["invalid_metadata", "source.json"])
def test_unreadable_project_parameters_return_safe_chinese_issue(shelf, kind):
    service, healthy, damaged = shelf
    app = create_app("test-token", app_data_dir=service.root, default_config_path=CONFIG)
    damage(service, damaged.project_id, kind)
    with TestClient(
        app, headers={"Authorization": "Bearer test-token"}, raise_server_exceptions=False
    ) as client:
        response = client.get(f"/projects/{damaged.project_id}/parameters")
        assert response.status_code == 409
        issue = response.json()["issues"][0]
        assert issue["code"] == "project_unreadable" and issue["where"] == "projectId"
        assert "作品数据无法读取" in issue["message"]
        assert str(service.root) not in response.text
        assert "Traceback" not in response.text and "损坏内容" not in response.text
        assert client.get(f"/projects/{healthy.project_id}/parameters").status_code == 200


def test_repaired_project_becomes_readable_without_restart(shelf):
    service, healthy, damaged = shelf
    path = service.root / "projects" / damaged.project_id / "project.json"
    original = path.read_bytes()
    damage(service, damaged.project_id, "invalid_metadata")
    assert_isolated(service.list(), healthy, damaged)
    path.write_bytes(original)
    assert {p.project_id: p for p in service.list()} == {
        healthy.project_id: healthy,
        damaged.project_id: damaged,
    }
    assert service.parameters(damaged.project_id) == AdaptationParameters()
