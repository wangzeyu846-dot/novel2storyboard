"""导出 HTTP 只接受固定合同；使用公开示例验证真实内存交付。"""

import base64
import hashlib
import io
import zipfile
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from novel2storyboard.server.app import create_app

ROOT = Path(__file__).parents[2]
EXAMPLE = ROOT / "desktop/packaging/examples/webnovel"
PREFIX = "/projects/example-webnovel/exports"
SELECTION = {"format": "json", "episodeIds": ["E01"], "includeUnconfirmed": True}


@pytest.fixture
def export_http(tmp_path, monkeypatch):
    for name in ("DEEPSEEK_API_KEY", "DASHSCOPE_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    app = create_app(
        "export-test-token",
        app_data_dir=tmp_path / "应用数据",
        default_config_path=ROOT / "n2s.example.toml",
        example_dir=EXAMPLE,
        client_factory=lambda _: pytest.fail("免费导出不能创建模型客户端"),
    )

    def no_job(*args, **kwargs):
        pytest.fail("导出请求不能创建或接续生成任务")

    monkeypatch.setattr(app.state.jobs, "start", no_job)
    monkeypatch.setattr(app.state.jobs, "resolve", no_job)
    with TestClient(app, headers={"Authorization": "Bearer export-test-token"}) as client:
        yield app, client


@pytest.mark.parametrize("format", ["xlsx", "json", "pdf"])
def test_example_exports_actual_contract_and_payload(export_http, format):
    app, client = export_http
    selection = {**SELECTION, "format": format}
    preview = client.post(f"{PREFIX}/preview", json=selection)
    assert preview.status_code == 200
    assert preview.json()["canExport"] and preview.json()["selectedEpisodeCount"] == 1
    result = client.post(
        f"{PREFIX}/prepare", json={**selection, "revision": preview.json()["revision"]}
    )
    assert result.status_code == 200
    data = result.json()
    assert data["kind"] == format and data["episodeCount"] == 1
    assert not {"path", "filePath", "exportId", "saveLocationLabel"}.intersection(data)
    assert data["fileName"].endswith(".zip" if format == "json" else f".{format}")
    if format == "pdf":
        assert "contentBase64" not in data
        assert len(data["document"]["episodes"]) == 1
        assert data["document"]["episodes"][0]["shotCount"] == 29
    else:
        content = base64.b64decode(data["contentBase64"], validate=True)
        assert len(content) == data["byteLength"]
        assert hashlib.sha256(content).hexdigest() == data["sha256"]
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            if format == "json":
                assert set(archive.namelist()) == {
                    "review1/bible.json",
                    "n5/E01.json",
                    "导出说明.json",
                    "请先阅读.txt",
                }
                assert archive.read("n5/E01.json") == (EXAMPLE / "n5/E01.json").read_bytes()
            else:
                assert "xl/worksheets/sheet2.xml" in archive.namelist()
    assert not app.state.jobs.store.records


@pytest.mark.parametrize("operation", ["preview", "prepare"])
def test_export_auth_precedes_any_data_access(export_http, operation):
    _, client = export_http
    response = client.post(
        f"{PREFIX}/{operation}", json=SELECTION, headers={"Authorization": "Bearer wrong"}
    )
    assert response.status_code == 401
    assert response.json()["issues"][0]["code"] == "unauthorized"


@pytest.mark.parametrize("operation", ["preview", "prepare"])
@pytest.mark.parametrize(
    "change",
    [
        {"path": "/private/秘密.txt"},
        {"format": "html"},
        {"episodeIds": ["../../秘密"]},
        {"includeUnconfirmed": "true"},
        {"episodeIds": ["E01", "E01"]},
    ],
)
def test_export_rejects_extra_and_invalid_body_fields(export_http, operation, change):
    _, client = export_http
    body = {**SELECTION, **({"revision": "known"} if operation == "prepare" else {}), **change}
    response = client.post(f"{PREFIX}/{operation}", json=body)
    assert response.status_code == 422
    assert response.json()["issues"]
    assert "秘密" not in response.text


@pytest.mark.parametrize("operation", ["preview", "prepare"])
@pytest.mark.parametrize("body", [b"{", b"null", b"[]", b""])
def test_export_rejects_malformed_or_missing_body(export_http, operation, body):
    _, client = export_http
    response = client.post(
        f"{PREFIX}/{operation}", content=body, headers={"Content-Type": "application/json"}
    )
    assert response.status_code == 422
    assert response.json()["issues"]


@pytest.mark.parametrize("operation", ["preview", "prepare"])
def test_export_rejects_query_even_with_valid_body(export_http, operation):
    _, client = export_http
    preview = client.post(f"{PREFIX}/preview", json=SELECTION)
    assert preview.status_code == 200
    body = {
        **SELECTION,
        **({"revision": preview.json()["revision"]} if operation == "prepare" else {}),
    }
    response = client.post(f"{PREFIX}/{operation}?path=/private/秘密.txt", json=body)
    assert response.status_code == 422
    assert response.json()["issues"][0]["code"] == "invalid_parameter"
    assert "秘密" not in response.text


@pytest.mark.parametrize(
    ("method", "path", "expected"),
    [
        ("GET", f"{PREFIX}/preview", 405),
        ("GET", f"{PREFIX}/prepare", 405),
        ("POST", f"{PREFIX}/download", 404),
        ("POST", "/projects/not-a-project/exports/preview", 404),
    ],
)
def test_export_exposes_only_fixed_routes(export_http, method, path, expected):
    _, client = export_http
    response = client.request(method, path, json=SELECTION)
    assert response.status_code == expected
    assert response.json()["issues"]


def test_http_prepare_rejects_revision_after_project_changes(
    review2_http, edit_json, storage_bytes
):
    app, client, project_id, store, _, _ = review2_http
    prefix = f"/projects/{project_id}/exports"
    preview = client.post(f"{prefix}/preview", json=SELECTION)
    assert preview.status_code == 200 and preview.json()["canExport"]
    edit_json(store, "n5/E01", lambda data: data["episode"].update(title="作者更新的集标题"))
    before = storage_bytes(app.state.projects.root)
    response = client.post(
        f"{prefix}/prepare", json={**SELECTION, "revision": preview.json()["revision"]}
    )
    assert response.status_code == 409
    assert response.json()["issues"][0]["code"] == "export_changed"
    assert storage_bytes(app.state.projects.root) == before
