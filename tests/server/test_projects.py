"""项目 HTTP 边界和索引发布：临时目录，无密钥、无模型客户端。"""

import json
import os
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from starlette.testclient import TestClient

from novel2storyboard.pipeline.store import SOURCE, RunStore
from novel2storyboard.server.app import create_app
from novel2storyboard.server.models import AdaptationParameters
from novel2storyboard.server.projects import ProjectService

ROOT = Path(__file__).parents[2]
TEXT = "第一章 雨夜\n沈砚推开门。\n第二章 来信\n桌上放着一封信。"
TOKEN = "测试专用令牌"


@pytest.fixture
def service(tmp_path):
    return ProjectService(tmp_path / "应用数据", ROOT / "n2s.example.toml")


def create(service, name="测试作品"):
    preview = service.preview(TEXT)
    return service.create(name, preview.preview_id, AdaptationParameters())


def test_create_list_reopen_remove_keep_all_files(service):
    project = create(service, "../同名作品")
    second = create(service, "../同名作品")
    assert str(UUID(project.project_id)) == project.project_id != second.project_id
    root = service.root / "projects" / project.project_id
    assert RunStore(root).keys() == ["settings", "source"]
    assert project.stage == "new" and project.spent_yuan == 0
    assert project.cost_source == "recorded" and project.episode_count is None
    assert not (root / "calls").exists()
    reopened = ProjectService(service.root, ROOT / "n2s.example.toml")
    assert {p.project_id for p in reopened.list()} == {project.project_id, second.project_id}
    before = {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}
    assert reopened.remove(project.project_id).removed
    assert not reopened.remove(project.project_id).removed
    assert {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()} == before
    assert [p.project_id for p in reopened.list()] == [second.project_id]


def test_failed_index_publish_keeps_previous_projects_and_cleans_new_directory(
    service, monkeypatch
):
    first = create(service)
    before = (service.root / "projects.json").read_bytes()
    replace = os.replace

    def fail_index(source, target):
        if Path(target) == service.root / "projects.json":
            raise OSError("模拟磁盘写入失败，包含不应回显的路径")
        replace(source, target)

    monkeypatch.setattr(os, "replace", fail_index)
    with pytest.raises(OSError):
        create(service, "第二部作品")
    assert (service.root / "projects.json").read_bytes() == before
    assert [p.name for p in (service.root / "projects").iterdir()] == [first.project_id]
    assert service.list()[0].project_id == first.project_id


def test_index_traversal_and_symlink_never_open_external_files(service, tmp_path):
    project = create(service)
    path = service.root / "projects.json"
    original = path.read_bytes()
    data = json.loads(original)
    data["projects"][0]["run_dir"] = "../外部目录"
    path.write_text(json.dumps(data))
    with pytest.raises(Exception, match="索引"):
        service.list()
    path.write_bytes(original)
    directory = service.root / "projects" / project.project_id
    backup = tmp_path / "保留作品"
    directory.rename(backup)
    directory.symlink_to(backup, target_is_directory=True)
    with pytest.raises(Exception, match="目录"):
        service.parameters(project.project_id)
    assert (backup / "source.json").exists()


def test_http_import_create_parameters_and_safe_errors(tmp_path):
    root = tmp_path / "应用数据"
    app = create_app("test-token", app_data_dir=root, default_config_path=ROOT / "n2s.example.toml")
    with TestClient(app) as client:
        assert client.get("/projects").status_code == 401
        client.headers["Authorization"] = "Bearer test-token"
        defaults = client.get("/projects/defaults").json()
        preview = client.post("/imports/preview", json={"text": TEXT}).json()
        assert preview["chapterCount"] == 2 and not (root / "projects").exists()
        response = client.post(
            "/projects",
            json={
                "name": "作品",
                "previewId": preview["previewId"],
                "parameters": defaults,
            },
        )
        assert response.status_code == 201
        project_id = response.json()["projectId"]
        assert client.get(f"/projects/{project_id}/parameters").json() == defaults
        before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
        bad = client.put(f"/projects/{project_id}/parameters", json={"shots": [20, 1]})
        assert bad.status_code == 422 and bad.json()["issues"][0]["where"] == "shots"
        assert {p: p.read_bytes() for p in root.rglob("*") if p.is_file()} == before
        unknown = client.get(f"/projects/{uuid4()}/parameters")
        assert unknown.status_code == 404
        for bad_id in ("..", "非法ID", "%2e%2e%2f外部"):
            assert client.get(f"/projects/{bad_id}/parameters").status_code in (404, 422)
        assert client.delete(f"/projects/{project_id}").json() == {
            "removed": True,
            "message": "文件仍保留在应用数据目录。",
        }
        assert client.get("/projects").json() == []
        assert RunStore(root / "projects" / project_id).exists(SOURCE)


def test_http_storage_failure_and_bad_json_never_echo_paths_or_input(tmp_path, monkeypatch):
    root = tmp_path / "应用数据"
    app = create_app("test-token", app_data_dir=root, default_config_path=ROOT / "n2s.example.toml")
    with TestClient(app, raise_server_exceptions=False) as client:
        client.headers["Authorization"] = "Bearer test-token"
        bad = client.post("/imports/preview", content=b'{"text": "broken')
        assert bad.status_code == 422 and "broken" not in bad.text
        preview = client.post("/imports/preview", json={"text": TEXT}).json()

        def fail_replace(*args):
            raise OSError(str(root / "虚构密钥.txt"))

        monkeypatch.setattr(os, "replace", fail_replace)
        response = client.post(
            "/projects",
            json={
                "name": "失败作品",
                "previewId": preview["previewId"],
                "parameters": AdaptationParameters().model_dump(mode="json"),
            },
        )
        assert response.status_code == 500 and response.json()["issues"]
        assert str(root) not in response.text and "虚构密钥" not in response.text
