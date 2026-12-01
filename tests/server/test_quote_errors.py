"""合法 JSON 中的损坏引用也必须返回可展示的问题，不拖累其他作品。"""

import json
import shutil
from pathlib import Path

from starlette.testclient import TestClient

from novel2storyboard.pipeline.store import POINTS
from novel2storyboard.server.app import create_app
from novel2storyboard.server.models import AdaptationParameters
from novel2storyboard.server.projects import ProjectService


def test_broken_plot_reference_is_isolated_during_quote(tmp_path, finished):
    config = Path(__file__).parents[2] / "n2s.example.toml"
    projects = ProjectService(tmp_path / "应用数据", config)
    preview = projects.preview("一个健康作品的正文。")
    healthy, damaged = [
        projects.create(name, preview.preview_id, AdaptationParameters())
        for name in ("正常作品", "损坏引用作品")
    ]
    directory = projects.root / "projects" / damaged.project_id
    shutil.copytree(finished[0].root, directory, dirs_exist_ok=True)
    path = directory / f"{POINTS}.json"
    data = json.loads(path.read_text())
    data["plot_points"] = [p for p in data["plot_points"] if p["plot_point_id"] != "P01-03"]
    path.write_text(json.dumps(data, ensure_ascii=False))
    before = {p: p.read_bytes() for p in (directory / "calls").glob("*.json")}
    app = create_app("test-token", app_data_dir=projects.root, default_config_path=config)
    with TestClient(
        app, headers={"Authorization": "Bearer test-token"}, raise_server_exceptions=False
    ) as client:
        response = client.post(f"/projects/{damaged.project_id}/estimate", json={"action": "run"})
        assert response.status_code == 409
        issue = response.json()["issues"][0]
        assert issue["code"] == "project_unreadable" and "作品数据无法读取" in issue["message"]
        assert str(directory) not in response.text and "Traceback" not in response.text
        assert (
            client.post(
                f"/projects/{healthy.project_id}/estimate", json={"action": "run"}
            ).status_code
            == 200
        )
    assert {p: p.read_bytes() for p in (directory / "calls").glob("*.json")} == before
