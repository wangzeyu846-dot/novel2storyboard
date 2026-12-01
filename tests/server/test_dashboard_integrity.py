"""用联调种子的固定手算账目核对真实 HTTP 输出。"""

import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from novel2storyboard.server.app import create_app

ROOT = Path(__file__).resolve().parents[2]
SEED = ROOT / "desktop/tests/smoke/dashboard_seed.py"


def test_seeded_dashboard_preserves_denominators_and_unknowns(tmp_path):
    data = tmp_path / "隔离书架"
    resources = tmp_path / "评测资源"
    data.mkdir()
    config = data / "n2s.toml"
    config.write_text(
        re.sub(
            r"^base_url\s*=.*$",
            'base_url = "http://127.0.0.1:1/v1"',
            (ROOT / "n2s.example.toml").read_text(),
            flags=re.MULTILINE,
        )
    )
    assert SEED.is_file(), "缺少生成固定联调证据的隔离种子"
    prepared = subprocess.run(
        [sys.executable, str(SEED), str(data), str(resources)],
        cwd=ROOT,
        check=True,
        capture_output=True,
        timeout=30,
        env={"PYTHONPATH": str(ROOT / "src"), "HOME": str(tmp_path)},
    )
    ids = json.loads(prepared.stdout)
    # 零请求与零调用的分母贡献都是零，因此单看汇总无法证明夹具确实覆盖了它们。
    event_dir = data / "observations/v1/projects" / ids["newId"] / "events"
    events = [json.loads(path.read_bytes()) for path in event_dir.glob("*.json")]
    assert Counter(
        (row["outcome"], row["requestCount"])
        for row in events
        if row["eventType"] == "logical_call_finished"
    ) == {("returned", 1): 2, ("returned", 2): 1, ("failed", 2): 1, ("failed", 0): 1}
    assert sorted(
        (row["contentAttemptsStarted"], row["fallbackShotCount"], row["outputShotCount"])
        for row in events
        if row["eventType"] == "generation_finished" and row["artifactSaved"]
    ) == [(0, 2, 2), (1, 0, 4), (2, 1, 4)]
    token = "offline-fixture"
    app = create_app(
        token,
        app_data_dir=data,
        default_config_path=config,
        evaluation_resource_root=resources,
        client_factory=lambda _: pytest.fail("只读统计不得创建模型客户端"),
    )
    with TestClient(app, headers={"Authorization": f"Bearer {token}"}) as client:

        def query(key, period="all"):
            params = {"scope": "project", "projectId": ids[key]} if key else {"scope": "all"}
            result = client.get("/dashboard", params={**params, "range": period})
            assert result.status_code == 200
            return result.json()

        def metrics(report, section="recorded"):
            return {m["key"]: m for m in report[section]}

        new = query("newId")
        rows = metrics(new)
        for key, expected in {
            "network_retries": (2, 4, 2),
            "network_retry_rate": (2, 4, 50),
            "logical_ms": (4000, 4, 1000),
            "response_ms": (1200, 3, 400),
            "generation_ms": (11000, 3, 11000 / 3),
            "content_retries": (1, 2, 1),
            "first_pass_rate": (1, 2, 50),
            "fallback_shot_rate": (3, 10, 30),
            "fallback_generation_rate": (2, 3, 200 / 3),
            "input_tokens": (3000, 3, 3000),
            "output_tokens": (1500, 3, 1500),
            "estimated_cost": (0.018, 3, 0.018),
        }.items():
            m = rows[key]
            assert (m["numerator"], m["denominator"], m["value"]) == pytest.approx(expected), key
        assert [
            rows[k]["value"]
            for k in (
                "author_saves",
                "author_handles",
                "author_deletes",
                "author_approvals",
                "author_rejected",
            )
        ] == [1] * 5
        recent = query("mixedId", "last7Days")
        assert recent["dateUnknownCount"] == 1 and recent["dateUnknownCost"]["value"] == 0.25
        assert metrics(recent, "selectedResponses")["responses"]["value"] == 1
        unfinished = metrics(query("incompleteId"))
        for key in ("network_retry_rate", "author_saves"):
            assert (
                unfinished[key]["value"],
                unfinished[key]["state"],
                unfinished[key]["unknownCount"],
            ) == (None, "unknown", 1)
        shelf = query(None)
        assert (shelf["coverage"]["projectCount"], shelf["coverage"]["unavailableProjects"]) == (
            7,
            1,
        )
        assert metrics(shelf, "historical")["responses"]["value"] == 7
        assert metrics(shelf, "historical")["estimated_cost"]["value"] == pytest.approx(1.274)
        evaluation = client.get("/dashboard/evaluation").json()
        assert evaluation["state"] == "ok" and evaluation["schemaVersion"] == 1
        groups = {g["identity"]["datasetName"]: g for g in evaluation["groups"]}
        assert set(groups) == {"联调有效评分", "联调全部排除", "联调缺评分卡"}
        for name, state, total, count, value, excluded in [
            ("联调有效评分", "ok", 11, 3, 11 / 3, 0),
            ("联调全部排除", "partial", 0, 0, None, 2),
            ("联调缺评分卡", "unknown", None, None, None, None),
        ]:
            score = metrics(groups[name], "judge")["basis_honesty"]
            assert (
                score["state"],
                score["numerator"],
                score["denominator"],
                score["value"],
                score["unknownCount"],
            ) == (state, total, count, value, excluded)
        assert groups["联调缺评分卡"]["rubricVersionLabel"] == "未知版本"
        by_model = {
            g["name"]: metrics(g, "metrics")
            for g in query("oldId")["groups"]
            if g["dimension"] == "model"
        }
        assert by_model["legacy-model"]["estimated_cost"]["value"] == 0.4000125
        assert by_model["legacy-second"]["estimated_cost"]["value"] == 0.5999875
