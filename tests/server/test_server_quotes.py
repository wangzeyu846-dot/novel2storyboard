"""报价与确认全用临时作品和假模型；任何拒绝都必须发生在调用前。"""

import shutil
from dataclasses import replace
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from novel2storyboard.pipeline.config import load_config
from novel2storyboard.pipeline.cost import estimate_cost
from novel2storyboard.pipeline.llm import FakeLLM
from novel2storyboard.pipeline.nodes.n0_preprocess import Source
from novel2storyboard.pipeline.runner import run
from novel2storyboard.pipeline.store import SOURCE, RunStore
from novel2storyboard.server.app import create_app
from novel2storyboard.server.errors import ServiceError
from novel2storyboard.server.models import AdaptationParameters, RerunRequest, RunRequest
from novel2storyboard.server.projects import ProjectService
from novel2storyboard.server.quotes import QuoteService

ROOT = Path(__file__).parents[2]
CONFIG = ROOT / "n2s.example.toml"
KEYS = frozenset({"DEEPSEEK_API_KEY", "DASHSCOPE_API_KEY"})


@pytest.fixture
def setup(tmp_path):
    projects = ProjectService(tmp_path / "应用数据", CONFIG)
    preview = projects.preview((ROOT / "tests/fixtures/pipeline/novel_3ch.txt").read_text())
    project = projects.create("测试作品", preview.preview_id, AdaptationParameters())
    return projects, QuoteService(projects, available_keys=KEYS), project.project_id


def project_store(projects, project_id):
    return RunStore(projects.root / "projects" / project_id)


def test_first_quote_matches_core_and_can_run_only_after_confirmation(setup, full_replies):
    projects, quotes, project_id = setup
    quote = quotes.estimate(project_id, RunRequest(action="run"))
    store = project_store(projects, project_id)
    core = estimate_cost(store.read(SOURCE, Source), store, load_config(CONFIG), scope="next_gate")
    assert quote.scope == "review1" and quote.calls == 5 and quote.max_calls == 15
    assert quote.expected_cost_yuan == core.expected_cost
    assert quote.max_cost_yuan == core.max_cost
    assert [line.node for line in quote.lines] == ["n1", "n2", "n3"]
    assert "网络" in quote.detail and "审核点 1" in quote.detail
    assert "元" in quote.detail
    chapter = quotes.estimate(project_id, RerunRequest(action="rerun", key="n1/ch01"))
    assert chapter.scope == "unit" and chapter.calls == 1
    assert 0 < chapter.expected_cost_yuan <= chapter.max_cost_yuan <= quote.max_cost_yuan
    assert not store.exists("n1/ch01")
    assert quote.can_start and not (store.root / "calls").exists()
    llm = FakeLLM(full_replies())
    with quotes.validate(quote.quote_id, project_id, quote.request) as confirmed:
        # 从复核到核心调用结束一直持有作品占用，不能夹入参数变更。
        with pytest.raises(ServiceError, match="处理中"):
            projects.update_parameters(project_id, AdaptationParameters(style_note="变更"))
        result = run(
            confirmed.store,
            llm,
            confirmed.config,
            approve_cost=confirmed.approve_cost,
            estimate_scope="next_gate",
        )
    assert result.stopped_at == "review1" and len(llm.calls) == 5
    waiting = quotes.estimate(project_id, RunRequest(action="run"))
    assert waiting.calls == 0 and waiting.scope == "none" and not waiting.can_start
    assert "审核点 1" in waiting.detail


def test_missing_key_still_quotes_and_limit_does_not_block(setup):
    projects, quotes, project_id = setup
    projects.update_parameters(project_id, AdaptationParameters(max_cost_per_run=0.001))
    quote = quotes.estimate(project_id, RunRequest(action="run"))
    assert quote.can_start and quote.max_cost_yuan > quote.run_limit_yuan
    assert "上限" in quote.detail and "停止" in quote.detail
    missing = QuoteService(projects).estimate(project_id, quote.request)
    assert not missing.can_start and missing.blocked_issues[0].code == "missing_key"
    assert "设置" in missing.blocked_issues[0].message
    assert missing.max_cost_yuan == quote.max_cost_yuan


@pytest.mark.parametrize(
    "change", ["parameters", "file", "prompt", "config", "instance", "request", "unknown"]
)
def test_changed_quote_never_calls_model(setup, monkeypatch, change):
    from novel2storyboard.pipeline import repair
    from novel2storyboard.pipeline.config_io import save_config

    projects, quotes, project_id = setup
    request = RunRequest(action="run")
    quote = quotes.estimate(project_id, request)
    store = project_store(projects, project_id)
    if change == "parameters":
        projects.update_parameters(project_id, AdaptationParameters(style_note="新的风格"))
    elif change == "file":
        source = store.read(SOURCE, Source)
        source.chapters[0].paragraphs[0].text += "雨停了。"
        store.write_as_author(SOURCE, source)
    elif change == "config":
        config = load_config(store.root / "n2s.toml")
        config.models[config.nodes["n1"].model].input_price += 0.01
        save_config(store.root / "n2s.toml", config)
    elif change == "prompt":
        original = repair.load_prompt
        monkeypatch.setattr(
            repair, "load_prompt", lambda node: (99, original(node)[1] + "新增提示")
        )
    elif change == "instance":
        quotes = QuoteService(projects, available_keys=KEYS)
    elif change == "request":
        request = RerunRequest(action="rerun", key="n1/ch01")
    else:
        quote.quote_id = "伪造报价"
    llm = FakeLLM({})
    with (
        pytest.raises(ServiceError) as caught,
        quotes.validate(quote.quote_id, project_id, request, force=True) as confirmed,
    ):
        run(
            confirmed.store,
            llm,
            confirmed.config,
            approve_cost=confirmed.approve_cost,
            estimate_scope="next_gate",
        )
    assert caught.value.status_code == 409
    assert caught.value.issues[0].code == "quote_changed"
    assert not llm.calls


def test_quote_cannot_be_used_for_another_project(setup):
    projects, quotes, project_id = setup
    quote = quotes.estimate(project_id, RunRequest(action="run"))
    preview = projects.preview("另一部作品的正文。")
    other = projects.create("另一部", preview.preview_id, AdaptationParameters())
    with (
        pytest.raises(ServiceError, match="重新报价"),
        quotes.validate(quote.quote_id, other.project_id, quote.request),
    ):
        pytest.fail("不能把一部作品的报价用于另一部")


def test_confirmation_uses_original_unrounded_amount(setup):
    _projects, quotes, project_id = setup
    quote = quotes.estimate(project_id, RunRequest(action="run"))
    original = quote.max_cost_yuan
    # 页面可随意修改收到的副本，但不能修改后台登记的金额。
    quote.max_cost_yuan = 1000
    with quotes.validate(quote.quote_id, project_id, quote.request) as confirmed:
        core = estimate_cost(
            confirmed.store.read(SOURCE, Source),
            confirmed.store,
            confirmed.config,
            scope="next_gate",
        )
        assert confirmed.quote.max_cost_yuan == original
        assert confirmed.approve_cost(core)
        tiny_increase = replace(core, max_cost=core.max_cost + 0.000000001)
        assert f"{tiny_increase.max_cost:.2f}" == f"{core.max_cost:.2f}"
        with pytest.raises(ServiceError, match="重新报价"):
            confirmed.approve_cost(tiny_increase)


@pytest.mark.parametrize(
    "key", ["../source", "n1/ch99", "n4/E01/extra", "n5/E01.pristine", "n2/../source"]
)
def test_unknown_artifact_key_is_rejected_before_quote(setup, key):
    projects, quotes, project_id = setup
    with pytest.raises(ServiceError) as caught:
        quotes.estimate(project_id, RerunRequest(action="rerun", key=key))
    assert caught.value.status_code == 422 and caught.value.issues[0].where == "key"
    assert not (project_store(projects, project_id).root / "calls").exists()


def test_rerun_binds_human_changes_and_force_cannot_bypass_changes(setup, staged_store, edit_json):
    projects, quotes, project_id = setup
    store = project_store(projects, project_id)
    shutil.copytree(staged_store.root, store.root, dirs_exist_ok=True)
    edit_json(store, "n1/ch01", lambda data: data["plot_points"][0].update(summary="作者的修改"))
    quote = quotes.estimate(project_id, RerunRequest(action="rerun", key="n1/ch01"))
    assert quote.scope == "unit" and quote.calls == 1 and quote.human_changes == ["第 1 章理解"]
    with (
        pytest.raises(ServiceError) as caught,
        quotes.validate(quote.quote_id, project_id, quote.request),
    ):
        pytest.fail("覆盖人工修改必须二次确认")
    assert caught.value.issues[0].code == "human_changes"
    with quotes.validate(quote.quote_id, project_id, quote.request, force=True):
        pass
    edit_json(store, "n1/ch01", lambda data: data["plot_points"][0].update(summary="再次修改"))
    with (
        pytest.raises(ServiceError, match="重新报价"),
        quotes.validate(quote.quote_id, project_id, quote.request, force=True),
    ):
        pytest.fail("即使覆盖清单未变，内容变了也要重新报价")


def test_stale_artifacts_are_reported_without_automatic_rerun(setup, finished):
    projects, quotes, project_id = setup
    store, _ = finished
    shutil.copytree(store.root, project_store(projects, project_id).root, dirs_exist_ok=True)
    projects.update_parameters(project_id, AdaptationParameters(duration_sec=(70, 95)))
    quote = quotes.estimate(project_id, RunRequest(action="run"))
    assert quote.calls == 0 and not quote.can_start
    assert "第 1 集剧本 已过期" in quote.detail and "n4/E01" not in quote.detail


def test_http_quote_has_no_paths_and_does_not_accept_client_prices(setup):
    projects, _, project_id = setup
    app = create_app("test-token", app_data_dir=projects.root, default_config_path=CONFIG)
    with TestClient(app) as client:
        path = f"/projects/{project_id}/estimate"
        assert client.post(path, json={"action": "run"}).status_code == 401
        client.headers["Authorization"] = "Bearer test-token"
        response = client.post(path, json={"action": "run"})
        assert response.status_code == 200
        data = response.json()
        assert data["scope"] == "review1" and data["maxCalls"] == 15
        assert not data["canStart"] and "设置" in data["blockedIssues"][0]["message"]
        assert str(projects.root) not in response.text and "api_key_env" not in response.text
        assert client.post(path, json={"action": "run", "maxCostYuan": 0}).status_code == 422
        assert client.post(path, json={"action": "rerun", "key": "../../source"}).status_code == 422
        assert (
            client.post("/projects/example-webnovel/estimate", json={"action": "run"}).status_code
            == 403
        )
        assert not (project_store(projects, project_id).root / "calls").exists()


def test_review2_confirmation_runs_core_and_other_projects_remain_readable(
    setup, staged_store, source, config, full_replies
):
    from concurrent.futures import ThreadPoolExecutor

    from novel2storyboard.pipeline.review import confirm_review1

    projects, quotes, project_id = setup
    store = project_store(projects, project_id)
    shutil.copytree(staged_store.root, store.root, dirs_exist_ok=True)
    assert confirm_review1(store, source, config).ok
    quote = quotes.estimate(project_id, RunRequest(action="run"))
    assert quote.scope == "review2" and quote.calls == 4
    llm = FakeLLM(full_replies())
    with (
        ThreadPoolExecutor(max_workers=1) as pool,
        quotes.validate(quote.quote_id, project_id, quote.request) as confirmed,
    ):
        assert pool.submit(projects.list).result(timeout=2)[0].project_id == project_id
        result = run(
            confirmed.store,
            llm,
            confirmed.config,
            approve_cost=confirmed.approve_cost,
            estimate_scope="next_gate",
        )
    assert result.stopped_at == "review2" and len(llm.calls) == 4


def test_pristine_change_invalidates_rerun_quote(setup, finished, edit_json):
    projects, quotes, project_id = setup
    store = project_store(projects, project_id)
    shutil.copytree(finished[0].root, store.root, dirs_exist_ok=True)
    quote = quotes.estimate(project_id, RerunRequest(action="rerun", key="n5/E01"))
    edit_json(
        store,
        "n5/E01.pristine",
        lambda data: data["episode"]["scenes"][0]["shots"][0].update(action="变更原始对照"),
    )
    with (
        pytest.raises(ServiceError, match="重新报价"),
        quotes.validate(quote.quote_id, project_id, quote.request, force=True),
    ):
        pytest.fail("原始对照改变后不能沿用旧的覆盖确认")


def test_failed_existing_output_requires_confirmation_before_run(setup, staged_store, edit_json):
    from novel2storyboard.pipeline.store import Status

    projects, quotes, project_id = setup
    store = project_store(projects, project_id)
    shutil.copytree(staged_store.root, store.root, dirs_exist_ok=True)
    store.set_status("n1/ch01", Status.FAILED)
    edit_json(
        store, "n1/ch01", lambda data: data["plot_points"][0].update(summary="失败后人工修订")
    )
    quote = quotes.estimate(project_id, RunRequest(action="run"))
    assert quote.calls == 1 and quote.human_changes == ["第 1 章理解"]
    with (
        pytest.raises(ServiceError, match="人工修改"),
        quotes.validate(quote.quote_id, project_id, quote.request),
    ):
        pytest.fail("往下运行也不能覆盖失败产物中的人工修改")


def test_unreadable_board_change_uses_chinese_name(setup, finished):
    projects, quotes, project_id = setup
    store = project_store(projects, project_id)
    shutil.copytree(finished[0].root, store.root, dirs_exist_ok=True)
    (store.root / "n5/E01.pristine.json").write_text("损坏")
    quote = quotes.estimate(project_id, RerunRequest(action="rerun", key="n5/E01"))
    assert quote.request.key == "n5/E01"
    assert quote.human_changes == ["第 1 集分镜（文件被改动过，且已无法读取）"]
