"""经本地 HTTP 入口验证两个看板的鉴权、输入边界与零写入。"""

import hashlib
import shutil
import stat
from pathlib import Path
from uuid import uuid4

import pytest
from starlette.testclient import TestClient

from novel2storyboard.server.app import create_app
from novel2storyboard.server.models import AdaptationParameters
from novel2storyboard.server.project_access import EXAMPLE_ID

ROOT = Path(__file__).parents[2]
TOKEN = "dashboard-http-fixture"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
SNAPSHOT = "dashboard-summary.json"


def fingerprint(root: Path) -> dict:
    """记录相对名称、文件类型、权限、修改时间与正文指纹，也能发现新增空目录。"""
    entries = {}
    for item in [root, *root.rglob("*")]:
        info = item.lstat()
        digest = (
            hashlib.sha256(item.read_bytes()).hexdigest() if stat.S_ISREG(info.st_mode) else None
        )
        entries[item.relative_to(root)] = (info.st_mode, info.st_mtime_ns, digest)
    return entries


def isolated_summary(root: Path) -> None:
    from novel2storyboard.server.dashboard_evaluation import (
        EvaluationGroup,
        EvaluationIdentity,
        EvaluationMetric,
        EvaluationSnapshot,
        SnapshotSource,
    )

    fake = "完全虚构的评测统计来源".encode()
    digest = hashlib.sha256(fake).hexdigest()
    group = EvaluationGroup(
        identity=EvaluationIdentity(
            dataset_name="测试评测集", node="n1", rubric_version=1, experiment="test", repeat=1
        ),
        variant="frozen",
        sample_count=1,
        source_sha256s=[digest],
        program={},
        judge={
            "accuracy": EvaluationMetric(state="ok", numerator=4, denominator=1, excluded_count=0)
        },
        exact={},
        within_one={},
    )
    snapshot = EvaluationSnapshot(
        schemaVersion=1,
        sources=[SnapshotSource(sha256=digest, size_bytes=len(fake))],
        groups=[group],
    )
    root.mkdir(parents=True)
    (root / SNAPSHOT).write_text(snapshot.model_dump_json(), encoding="utf-8")


@pytest.fixture
def dashboard_app(review2_storage_case, tmp_path, monkeypatch):
    projects, store, *_ = review2_storage_case
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
    return (
        create_app(
            TOKEN,
            app_data_dir=projects.root,
            default_config_path=ROOT / "n2s.example.toml",
            client_factory=lambda _: pytest.fail("看板读取不得创建模型客户端"),
        ),
        store,
        tmp_path,
    )


def test_dashboard_routes_require_bearer_authentication(dashboard_app):
    app, _, _ = dashboard_app
    with TestClient(app) as client:
        for path in ("/dashboard?scope=all", "/dashboard/evaluation"):
            unauthorized = client.get(path)
            assert unauthorized.status_code == 401
            assert unauthorized.json()["issues"][0]["code"] == "unauthorized"
            wrong = client.get(path, headers={"Authorization": "Bearer wrong"})
            assert wrong.status_code == 401


@pytest.mark.parametrize(
    "query",
    [
        "",
        "?scope=somewhere",
        "?scope=",
        "?scope=project",
        "?scope=all&projectId=",
        "?scope=all&projectId=example-webnovel",
        "?scope=project&projectId=not-a-uuid",
        "?scope=project&projectId=../private-fixture",
        "?scope=project&projectId=https%3A%2F%2Fprivate-fixture",
        "?scope=project&projectId=12345678123456781234567812345678",
        "?scope=all&range=thisRun",
        "?scope=all&range=",
        "?scope=all&path=/fixture",
        "?scope=all&%70ath=/fixture",
        "?scope=all&url=https://fixture.invalid",
        "?scope=all&scope=all",
        "?scope=all&%73cope=project",
        "?scope=all&",
        "?scope=all&range=" + "x" * 257,
        "?scope=all&range=all&range=last7Days",
        "?scope=project&projectId=example-webnovel&projectId=example-webnovel",
    ],
)
def test_dashboard_rejects_bad_or_duplicate_query_without_returning_input(dashboard_app, query):
    app, _, _ = dashboard_app
    with TestClient(app, headers=AUTH) as client:
        response = client.get("/dashboard" + query)
    assert response.status_code == 422
    assert response.json()["issues"][0]["code"] == "invalid_parameter"
    assert "private-fixture" not in response.text and "fixture.invalid" not in response.text


@pytest.mark.parametrize("query", ["?scope=all", "?path=/fixture", "?unknown=", "?&&"])
def test_dashboard_evaluation_rejects_any_query(query):
    with TestClient(create_app(TOKEN), headers=AUTH) as client:
        response = client.get("/dashboard/evaluation" + query)
    assert response.status_code == 422
    assert response.json()["issues"][0]["code"] == "invalid_parameter"


@pytest.mark.parametrize("path", ["/dashboard?scope=all", "/dashboard/evaluation"])
@pytest.mark.parametrize("body", [b"{}", b"null", b" ", b'{"url":"https://fixture.invalid"}'])
def test_dashboard_rejects_any_nonempty_get_body(dashboard_app, path, body):
    app, _, _ = dashboard_app
    with TestClient(app, headers=AUTH) as client:
        response = client.request("GET", path, content=body)
    assert response.status_code == 422
    assert response.json()["issues"][0]["code"] == "invalid_parameter"
    assert "fixture.invalid" not in response.text


@pytest.mark.parametrize(
    ("method", "path", "status"),
    [
        ("POST", "/dashboard", 405),
        ("PUT", "/dashboard", 405),
        ("POST", "/dashboard/evaluation", 405),
        ("DELETE", "/dashboard/evaluation", 405),
        ("GET", "/dashboard/evaluation/report.md", 404),
        ("GET", "/dashboard/projects/any-file", 404),
    ],
)
def test_dashboard_registers_no_mutable_or_arbitrary_path_routes(
    dashboard_app, method, path, status
):
    app, _, _ = dashboard_app
    with TestClient(app, headers=AUTH) as client:
        response = client.request(method, path)
    assert response.status_code == status


def test_dashboard_reads_ready_project_without_key_or_writing(dashboard_app):
    app, store, _ = dashboard_app
    root = app.state.projects.root
    before = fingerprint(root)
    with TestClient(app, headers=AUTH) as client:
        one = client.get("/dashboard", params={"scope": "project", "projectId": store.root.name})
        shelf = client.get("/dashboard", params={"scope": "all", "range": "last7Days"})
    assert one.status_code == shelf.status_code == 200
    assert one.json()["scope"] == "project"
    assert one.json()["range"] == "all"
    assert one.json()["projectId"] == store.root.name
    assert {row["key"]: row["value"] for row in one.json()["current"]}["generated_episodes"] == 2
    assert shelf.json()["scope"] == "all"
    assert shelf.json()["range"] == "last7Days"
    assert shelf.json()["coverage"]["availableProjects"] == 1
    assert "这是一段隔离测试正文" not in one.text and str(root) not in one.text
    assert fingerprint(root) == before
    assert not (root / "observations").exists()


def test_dashboard_busy_bad_missing_and_healthy_are_isolated(dashboard_app):
    app, store, _ = dashboard_app
    projects = app.state.projects
    preview = projects.preview("第一章 测试\n这是一部可安全读取的隔离作品。")
    healthy = projects.create("可读取作品", preview.preview_id, AdaptationParameters())
    target = store.root.name
    missing = str(uuid4())
    before = fingerprint(projects.root)
    with TestClient(app, headers=AUTH) as client:
        with projects.access.write(target):
            busy = client.get("/dashboard", params={"scope": "project", "projectId": target})
            shelf = client.get("/dashboard?scope=all")
        assert busy.status_code == shelf.status_code == 200
        assert busy.json()["reason"] == "busy" and "请稍后刷新" in busy.json()["message"]
        assert shelf.json()["coverage"]["availableProjects"] == 1
        assert {issue["projectId"] for issue in shelf.json()["unavailableProjects"]} == {target}
        absent = client.get("/dashboard", params={"scope": "project", "projectId": missing})
        assert absent.status_code == 200
        assert absent.json()["reason"] == "not_found"
        assert fingerprint(projects.root) == before
        store.path("source").write_bytes(b"{private-fixture")
        corrupt = fingerprint(projects.root)
        bad = client.get("/dashboard", params={"scope": "project", "projectId": target})
        shelf = client.get("/dashboard?scope=all")
        assert bad.status_code == shelf.status_code == 200
        assert bad.json()["state"] == "unavailable" and "private-fixture" not in bad.text
        assert shelf.json()["coverage"]["availableProjects"] == 1
        assert {issue["projectId"] for issue in shelf.json()["unavailableProjects"]} == {target}
        good = client.get(
            "/dashboard", params={"scope": "project", "projectId": healthy.project_id}
        )
        assert good.status_code == 200 and good.json()["state"] == "ok"
        assert fingerprint(projects.root) == corrupt


def test_dashboard_example_is_read_only_and_not_mixed_into_real_shelf(dashboard_app):
    from export_helpers import EXAMPLE

    initial, _, tmp_path = dashboard_app
    example = tmp_path / "示例副本"
    shutil.copytree(EXAMPLE, example)
    app = create_app(
        TOKEN,
        app_data_dir=initial.state.projects.root,
        default_config_path=ROOT / "n2s.example.toml",
        example_dir=example,
        client_factory=lambda _: pytest.fail("示例看板不得创建模型客户端"),
    )
    projects = app.state.projects
    before = fingerprint(projects.root), fingerprint(example)
    with TestClient(app, headers=AUTH) as client:
        standalone = client.get("/dashboard", params={"scope": "project", "projectId": EXAMPLE_ID})
        shelf = client.get("/dashboard?scope=all")
    assert standalone.status_code == shelf.status_code == 200
    assert standalone.json()["projectId"] == EXAMPLE_ID and standalone.json()["isExample"] is True
    assert shelf.json()["example"]["projectId"] == EXAMPLE_ID
    assert shelf.json()["coverage"]["projectCount"] == 1
    assert (fingerprint(projects.root), fingerprint(example)) == before
    assert not (projects.root / "observations").exists()


@pytest.mark.parametrize("kind", ["未配置", "缺失", "错误版本", "坏格式", "超限", "正常"])
def test_dashboard_evaluation_is_lazy_and_independent(dashboard_app, kind):
    first_app, store, tmp_path = dashboard_app
    projects = first_app.state.projects.root
    resource_root = tmp_path / "隔离报告资源"
    if kind in ("错误版本", "坏格式", "超限", "正常"):
        isolated_summary(resource_root)
    if kind == "错误版本":
        (resource_root / SNAPSHOT).write_text('{"schemaVersion":2,"sources":[],"groups":[]}')
    if kind == "坏格式":
        (resource_root / SNAPSHOT).write_bytes(b"{private-fixture")
    if kind == "超限":
        (resource_root / SNAPSHOT).write_bytes(b"x" * (1024 * 1024 + 1))
    app = create_app(
        TOKEN,
        app_data_dir=projects,
        default_config_path=ROOT / "n2s.example.toml",
        evaluation_resource_root=None if kind == "未配置" else resource_root,
        client_factory=lambda _: pytest.fail("评测读取不得创建模型客户端"),
    )
    before = fingerprint(tmp_path)
    with TestClient(app, headers=AUTH) as client:
        data = client.get("/dashboard/evaluation")
        one = client.get("/dashboard", params={"scope": "project", "projectId": store.root.name})
        assert client.get("/health").json() == {"status": "ok"}
    assert data.status_code == one.status_code == 200
    assert data.json()["state"] == ("ok" if kind == "正常" else "unavailable")
    if kind == "正常":
        group = data.json()["groups"][0]
        assert group["identity"]["datasetName"] == "测试评测集"
        assert group["judge"][0]["value"] == 4
    else:
        assert data.json()["reason"] == (
            "too_large" if kind == "超限" else "evaluation_unavailable"
        )
    assert "private-fixture" not in data.text and str(tmp_path) not in data.text
    assert fingerprint(tmp_path) == before
    if kind == "正常":
        app.state.projects.index.path.write_bytes(b"{private-fixture")
        damaged = fingerprint(tmp_path)
        with TestClient(app, headers=AUTH) as client:
            assert client.get("/dashboard?scope=all").json()["reason"] == "invalid_index"
            assert client.get("/dashboard/evaluation").json()["groups"] == data.json()["groups"]
        assert fingerprint(tmp_path) == damaged


def test_dashboard_runtime_uses_only_explicit_resource_root(tmp_path, monkeypatch):
    import sys

    from novel2storyboard.server import __main__ as entry
    from novel2storyboard.server import runtime

    explicit = tmp_path.resolve() / "明确报告根"
    isolated_summary(explicit)
    (explicit / "report.md").write_text("# 显式报告", encoding="utf-8")
    isolated_summary(tmp_path / "docs/eval")
    monkeypatch.chdir(tmp_path)
    apps = []

    class Listener:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

        def bind(self, address):
            assert address == ("127.0.0.1", 0)

    for env in (
        "JINGSHU_APP_DATA_DIR",
        "JINGSHU_DEFAULT_CONFIG",
        "JINGSHU_EXAMPLE_DIR",
        "JINGSHU_EVAL_REPORT_PATH",
        "DEEPSEEK_API_KEY",
        "DASHSCOPE_API_KEY",
    ):
        monkeypatch.delenv(env, raising=False)
    monkeypatch.setenv("JINGSHU_SERVER_TOKEN", TOKEN)
    # 旧报告位置和工作目录都包含同名摘要，但无明确启动参数时不得读取。
    monkeypatch.setenv("JINGSHU_EVAL_REPORT_PATH", str(explicit / "report.md"))
    monkeypatch.setenv("JINGSHU_EVALUATION_RESOURCE_ROOT", str(explicit))
    with monkeypatch.context() as patch:
        patch.setattr(runtime.socket, "socket", lambda *args: Listener())
        patch.setattr(runtime.ReadyServer, "run", lambda self, **_: apps.append(self.config.app))
        patch.setattr(entry, "configure_logging", lambda: None)
        patch.setattr(sys, "argv", ["jingshu-server"])
        assert entry.main() == 0
        patch.setattr(sys, "argv", ["jingshu-server", "--evaluation-resource-root", str(explicit)])
        assert entry.main() == 0

    before = fingerprint(tmp_path)
    with TestClient(apps[0], headers=AUTH) as client:
        assert client.get("/dashboard/evaluation").json()["state"] == "unavailable"
        assert client.get("/eval/report").status_code == 200
        no_projects = client.get("/dashboard?scope=all")
        assert no_projects.status_code == 503
        assert no_projects.json()["issues"][0]["code"] == "dashboard_unavailable"
    with TestClient(apps[1], headers=AUTH) as client:
        assert client.get("/dashboard/evaluation").json()["state"] == "ok"
    assert fingerprint(tmp_path) == before
