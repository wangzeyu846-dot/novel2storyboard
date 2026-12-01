"""本地服务只向持有本次启动令牌的调用方开放。"""

import pytest
from starlette.testclient import TestClient

from novel2storyboard.server.app import create_app

TOKEN = "test-only-jingshu-token"


def test_telemetry_environment_does_not_enable_export(monkeypatch, caplog):
    monkeypatch.setenv("FASTAPI_OTEL_AUTO_CONFIGURE", "true")
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://127.0.0.1:1")
    with caplog.at_level("WARNING", logger="fastapi"), TestClient(create_app(TOKEN)) as client:
        response = client.get("/health", headers={"Authorization": f"Bearer {TOKEN}"})

    assert response.status_code == 200
    assert not caplog.records


def test_health_returns_only_status(monkeypatch, capsys):
    monkeypatch.setenv("JINGSHU_TEST_SECRET", "test-only-provider-secret")
    with TestClient(create_app(TOKEN)) as client:
        response = client.get("/health", headers={"Authorization": f"Bearer {TOKEN}"})

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    captured = capsys.readouterr()
    for private in (TOKEN, "JINGSHU_TEST_SECRET", "test-only-provider-secret"):
        assert private not in response.text + captured.out + captured.err


@pytest.mark.parametrize("authorization", [None, "Bearer test-only-wrong-token", f"Basic {TOKEN}"])
def test_health_rejects_missing_or_wrong_token(authorization):
    headers = {} if authorization is None else {"Authorization": authorization}
    with TestClient(create_app(TOKEN)) as client:
        response = client.get("/health", headers=headers)

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.json() == {
        "issues": [
            {
                "code": "unauthorized",
                "where": "Authorization",
                "message": "本地服务认证失败，请重新打开应用。",
            }
        ]
    }
    assert TOKEN not in response.text
    assert "test-only-wrong-token" not in response.text


@pytest.mark.parametrize("token", ["", "   "])
def test_app_rejects_empty_startup_token(token):
    with pytest.raises(ValueError, match="缺少本地服务启动令牌"):
        create_app(token)


def test_documentation_is_disabled_and_routes_are_protected():
    with TestClient(create_app(TOKEN)) as client:
        for path in ("/docs", "/redoc", "/openapi.json"):
            assert client.get(path).status_code == 401
            assert client.get(path, headers={"Authorization": f"Bearer {TOKEN}"}).status_code == 404


def test_browser_origin_is_not_granted_cors_access():
    with TestClient(create_app(TOKEN)) as client:
        response = client.options(
            "/health",
            headers={
                "Origin": "https://example.com",
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "Authorization",
            },
        )

    assert response.status_code == 401
    assert "access-control-allow-origin" not in response.headers
