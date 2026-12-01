"""报告只读固定路径，参数和报告故障都不能影响健康服务。"""

import hashlib
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from novel2storyboard.server.app import create_app

ROOT = Path(__file__).parents[2]
REPORT = ROOT / "docs/eval/report.md"
HEADERS = {"Authorization": "Bearer report-test-token"}


def test_report_fixed_resource_is_readable_without_project_service():
    app = create_app("report-test-token", eval_report_path=REPORT)
    with TestClient(app, headers=HEADERS) as client:
        response = client.get("/eval/report")
        assert response.status_code == 200
        data = response.json()
        assert data["sourceName"] == "report.md"
        assert data["sourceSha256"] == hashlib.sha256(REPORT.read_bytes()).hexdigest()
        assert data["title"] == "评测报告：novel2storyboard 第一版"
        assert data["blocks"]
        assert "引用文件未随应用收录" in " ".join(data["notices"])
        assert client.get("/health").json() == {"status": "ok"}
        assert client.get("/projects").status_code == 404


@pytest.mark.parametrize("configured", [False, True])
def test_report_requires_token_before_reading(configured, tmp_path):
    app = create_app(
        "report-test-token", eval_report_path=tmp_path / "缺失报告.md" if configured else None
    )
    with TestClient(app) as client:
        response = client.get("/eval/report")
        assert response.status_code == 401
        assert response.json()["issues"][0]["code"] == "unauthorized"


@pytest.mark.parametrize(
    "kind", ["unconfigured", "missing", "oversized", "invalid_utf8", "symlink"]
)
@pytest.mark.parametrize("projects", [False, True])
def test_report_failure_is_safe_and_does_not_break_other_services(tmp_path, kind, projects):
    path = tmp_path / "秘密位置.md"
    if kind == "oversized":
        path.write_bytes(b"x" * (1024 * 1024 + 1))
    elif kind == "invalid_utf8":
        path.write_bytes(b"\xff\xfe")
    elif kind == "symlink":
        path.symlink_to(REPORT)
    options = (
        {"app_data_dir": tmp_path / "应用数据", "default_config_path": ROOT / "n2s.example.toml"}
        if projects
        else {}
    )
    app = create_app(
        "report-test-token", eval_report_path=None if kind == "unconfigured" else path, **options
    )
    with TestClient(app, headers=HEADERS) as client:
        response = client.get("/eval/report")
        assert 400 <= response.status_code < 600
        assert response.json()["issues"]
        assert "秘密位置" not in response.text and str(tmp_path) not in response.text
        assert "Traceback" not in response.text
        assert client.get("/health").json() == {"status": "ok"}
        if projects:
            assert client.get("/projects").json() == []


@pytest.mark.parametrize(
    "url",
    ["/eval/report?path=/private/秘密.md", "/eval/report?reportId=x", "/eval/report?unknown="],
)
def test_report_rejects_all_query_parameters(url):
    with TestClient(
        create_app("report-test-token", eval_report_path=REPORT), headers=HEADERS
    ) as client:
        response = client.get(url)
        assert response.status_code == 422
        assert response.json()["issues"][0]["code"] == "invalid_parameter"
        assert "秘密" not in response.text


@pytest.mark.parametrize("body", [b"{}", b"null", b"{", b" ", b'{"path":"/private/secret"}'])
def test_report_rejects_any_nonempty_get_body(body):
    with TestClient(
        create_app("report-test-token", eval_report_path=REPORT), headers=HEADERS
    ) as client:
        response = client.request("GET", "/eval/report", content=body)
        assert response.status_code == 422
        assert response.json()["issues"][0]["code"] == "invalid_parameter"
        assert "private" not in response.text


@pytest.mark.parametrize(
    ("method", "url", "status"),
    [
        ("POST", "/eval/report", 405),
        ("GET", "/eval/report/private", 404),
        ("GET", "/eval/reports", 404),
    ],
)
def test_report_has_no_generic_file_or_post_route(method, url, status):
    with TestClient(
        create_app("report-test-token", eval_report_path=REPORT), headers=HEADERS
    ) as client:
        response = client.request(method, url)
        assert response.status_code == status
        assert response.json()["issues"]
