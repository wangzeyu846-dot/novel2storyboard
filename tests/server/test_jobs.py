"""任务测试只运行隔离作品与可控假模型。"""

import asyncio
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event

import pytest

from novel2storyboard.pipeline.llm import FakeLLM, LLMError
from novel2storyboard.pipeline.store import RunStore
from novel2storyboard.server.errors import ServiceError
from novel2storyboard.server.events import stream_events
from novel2storyboard.server.jobs import JobManager
from novel2storyboard.server.models import AdaptationParameters, RerunRequest, RunRequest
from novel2storyboard.server.projects import ProjectService
from novel2storyboard.server.quotes import QuoteService

ROOT = Path(__file__).parents[2]
CONFIG = ROOT / "n2s.example.toml"


@pytest.fixture
def job_setup(tmp_path, full_replies):
    projects = ProjectService(tmp_path / "应用", CONFIG)
    text = (ROOT / "tests/fixtures/pipeline/novel_3ch.txt").read_text()
    ids = [
        projects.create(name, projects.preview(text).preview_id, AdaptationParameters()).project_id
        for name in ("甲", "乙")
    ]
    quotes = QuoteService(projects, available_keys=frozenset({"DEEPSEEK_API_KEY"}))
    llm = FakeLLM(full_replies())
    manager = JobManager(quotes, client_factory=lambda config: llm)
    return projects, quotes, manager, llm, ids


def start(quotes, manager, project_id, request_id="请求一"):
    quote = quotes.estimate(project_id, RunRequest(action="run"))
    return manager.start(project_id, quote.quote_id, request_id, False), quote


def test_confirmed_job_finishes_and_repeat_request_does_not_run_again(job_setup):
    projects, quotes, manager, llm, ids = job_setup
    snapshot, quote = start(quotes, manager, ids[0])
    result = manager.wait(snapshot.job_id, timeout=5)
    assert result.state == "finished" and result.stopped_at == "review1"
    assert len(result.ran) == 5 and len(llm.calls) == 5 and result.spent_yuan > 0
    events = manager.store.get(snapshot.job_id).events
    assert events[0].snapshot.current_key == "n1/ch01"
    assert [
        (event.type, event.snapshot.current_key or event.snapshot.ran[-1]) for event in events[:-1]
    ] == [(phase, key) for key in result.ran for phase in ("start", "done")]
    assert manager.start(ids[0], quote.quote_id, "请求一", False).job_id == snapshot.job_id
    assert len(llm.calls) == 5
    with pytest.raises(ServiceError) as caught:
        manager.start(ids[1], quote.quote_id, "请求一", False)
    assert caught.value.issues[0].code == "request_conflict"
    assert manager.cancel(snapshot.job_id).state == "finished"
    # 结束后作品占用已经释放。
    projects.update_parameters(ids[0], AdaptationParameters(style_note="作者修改"))


def test_busy_stop_and_failed_job_release_every_lock(job_setup):
    projects, quotes, manager, llm, ids = job_setup
    entered, release = Event(), Event()
    original = llm.complete

    def block(node, messages):
        entered.set()
        assert release.wait(5)
        return original(node, messages)

    llm.complete = block
    second = quotes.estimate(ids[1], RunRequest(action="run"))
    snapshot, quote = start(quotes, manager, ids[0])
    try:
        assert entered.wait(2)
        with ThreadPoolExecutor(max_workers=2) as pool:
            repeated = pool.submit(manager.start, ids[0], quote.quote_id, "请求一", False)
            assert repeated.result(2).job_id == snapshot.job_id
        with pytest.raises(ServiceError) as caught:
            manager.start(ids[1], second.quote_id, "请求二", False)
        assert caught.value.issues[0].code == "job_busy"
        with pytest.raises(ServiceError):
            projects.remove(ids[0])
        assert len(projects.list()) == 2
        assert manager.cancel(snapshot.job_id).state == "stop_requested"
    finally:
        release.set()
    result = manager.wait(snapshot.job_id, timeout=5)
    assert result.state == "cancelled" and result.ran == ["n1/ch01"]
    assert len(llm.calls) == 1
    store = RunStore(projects.root / "projects" / ids[0])
    assert store.exists("n1/ch01") and not store.exists("n1/ch02")
    llm.complete = original
    llm._replies["n1"] = [LLMError("虚构失败")]
    failed = manager.start(ids[1], second.quote_id, "请求二", False)
    assert manager.wait(failed.job_id, timeout=5).state == "failed"
    projects.update_parameters(ids[1], AdaptationParameters())


def test_rejected_confirmation_never_creates_client(job_setup):
    projects, quotes, manager, llm, ids = job_setup
    for quote_id in ("", "假报价"):
        with pytest.raises(ServiceError):
            manager.start(ids[0], quote_id, "未确认", False)
    quote = quotes.estimate(ids[0], RunRequest(action="run"))
    projects.update_parameters(ids[0], AdaptationParameters(style_note="已变化"))
    with pytest.raises(ServiceError, match="重新报价"):
        manager.start(ids[0], quote.quote_id, "过期", True)
    assert not llm.calls
    quotes.available_keys = frozenset()
    missing = quotes.estimate(ids[0], RunRequest(action="run"))
    with pytest.raises(ServiceError, match="设置"):
        manager.start(ids[0], missing.quote_id, "缺密钥", False)
    assert not llm.calls


def test_midway_failure_keeps_completed_units_and_cost(job_setup):
    _, quotes, manager, llm, ids = job_setup
    llm._replies["n1"][1] = LLMError("包含凭据的异常不能公开 secret-demo")
    snapshot, _ = start(quotes, manager, ids[0])
    result = manager.wait(snapshot.job_id, timeout=5)
    assert result.state == "failed" and result.ran == ["n1/ch01"]
    assert result.spent_yuan > 0 and "secret-demo" not in result.model_dump_json()
    assert "secret-demo" not in (manager.store.root / f"{result.job_id}.json").read_text()


def test_rerun_force_only_confirms_current_displayed_changes(job_setup, staged_store, edit_json):
    projects, quotes, manager, llm, ids = job_setup
    store = RunStore(projects.root / "projects" / ids[0])
    shutil.copytree(staged_store.root, store.root, dirs_exist_ok=True)
    edit_json(store, "n1/ch01", lambda data: data["plot_points"][0].update(summary="人工修订"))
    quote = quotes.estimate(ids[0], RerunRequest(action="rerun", key="n1/ch01"))
    with pytest.raises(ServiceError, match="人工修改"):
        manager.start(ids[0], quote.quote_id, "拒绝覆盖", False)
    assert not llm.calls
    edit_json(store, "n1/ch01", lambda data: data["plot_points"][0].update(summary="新增修订"))
    with pytest.raises(ServiceError, match="重新报价"):
        manager.start(ids[0], quote.quote_id, "清单已变", True)
    assert not llm.calls
    quote = quotes.estimate(ids[0], RerunRequest(action="rerun", key="n1/ch01"))
    snapshot = manager.start(ids[0], quote.quote_id, "确认覆盖", True)
    result = manager.wait(snapshot.job_id)
    assert result.state == "finished" and result.ran == ["n1/ch01"]
    assert len(llm.calls) == 1


def test_edited_script_rerun_needs_second_confirmation(job_setup, finished, edit_json):
    projects, quotes, manager, llm, ids = job_setup
    store = RunStore(projects.root / "projects" / ids[0])
    shutil.copytree(finished[0].root, store.root, dirs_exist_ok=True)
    key = "n4/E01"
    edit_json(store, key, lambda data: data["scenes"][0].update(summary="作者改过"))
    quote = quotes.estimate(ids[0], RerunRequest(action="rerun", key=key))
    assert quote.human_changes == ["第 1 集剧本"]
    with pytest.raises(ServiceError, match="人工修改"):
        manager.start(ids[0], quote.quote_id, "首次确认", False)
    assert not llm.calls and "作者改过" in store.read_text(key)
    job = manager.start(ids[0], quote.quote_id, "确认覆盖", True)
    assert manager.wait(job.job_id).ran == [key]
    assert [node for node, _ in llm.calls] == ["n4"]


def test_request_survives_restart_without_new_calls(job_setup):
    _, quotes, manager, llm, ids = job_setup
    snapshot, quote = start(quotes, manager, ids[0])
    manager.wait(snapshot.job_id)
    restarted = JobManager(quotes, client_factory=lambda _: pytest.fail("重复请求不能构造客户端"))
    assert restarted.start(ids[0], quote.quote_id, "请求一", False).job_id == snapshot.job_id
    assert len(llm.calls) == 5


def test_factory_failure_is_terminal_and_releases_slot(job_setup):
    from novel2storyboard.observations.reader import read_events

    projects, quotes, manager, llm, ids = job_setup

    def fail(_):
        raise RuntimeError("不应泄漏的内部信息")

    manager.client_factory = fail
    snapshot, _ = start(quotes, manager, ids[0])
    result = manager.wait(snapshot.job_id)
    assert result.state == "failed" and "内部信息" not in result.model_dump_json()
    assert not llm.calls
    observed = read_events(projects.root, ids[0]).events
    assert {e.event_type for e in observed} == {"batch_started", "batch_finished"}
    assert next(e for e in observed if e.event_type == "batch_finished").outcome == "failed"
    projects.update_parameters(ids[0], AdaptationParameters())
    manager.client_factory = lambda _: llm
    second, _ = start(quotes, manager, ids[1], "恢复后")
    assert manager.wait(second.job_id).state == "finished"


def test_simultaneous_starts_allow_one_paid_job(job_setup):
    from threading import Barrier

    _, quotes, manager, llm, ids = job_setup
    barrier, release = Barrier(2), Event()
    original = llm.complete

    def block(node, messages):
        assert release.wait(5)
        return original(node, messages)

    llm.complete = block
    prepared = [quotes.estimate(pid, RunRequest(action="run")) for pid in ids]

    def launch(i):
        barrier.wait(2)
        try:
            return manager.start(ids[i], prepared[i].quote_id, f"同时{i}", False)
        except ServiceError as error:
            return error

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(launch, i) for i in (0, 1)]
            results = [future.result(3) for future in futures]
        assert sum(isinstance(value, ServiceError) for value in results) == 1
        job = next(value for value in results if not isinstance(value, ServiceError))
        manager.cancel(job.job_id)
    finally:
        release.set()
    assert manager.wait(job.job_id).state == "cancelled"
    assert len(llm.calls) <= 1


def test_event_storage_failure_stops_calls_releases_locks_and_publishes_snapshot(
    job_setup, monkeypatch
):
    projects, quotes, manager, llm, ids = job_setup
    save = manager.store._save

    def fail_after_start(item):
        if item.snapshot.last_seq >= 2:
            raise OSError("虚构磁盘写入失败")
        save(item)

    monkeypatch.setattr(manager.store, "_save", fail_after_start)
    snapshot, _ = start(quotes, manager, ids[0])
    result = manager.wait(snapshot.job_id)
    assert result.state == "interrupted" and len(llm.calls) == 1
    messages = manager.store.messages(snapshot.job_id, 1)
    assert messages and messages[0].snapshot.state == "interrupted"
    projects.update_parameters(ids[0], AdaptationParameters())
    monkeypatch.setattr(manager.store, "_save", save)
    second = quotes.estimate(ids[1], RunRequest(action="run"))
    llm._replies["n1"] = [LLMError("虚构失败")]
    retry = manager.start(ids[1], second.quote_id, "存储恢复后", False)
    assert manager.wait(retry.job_id).state == "failed"


def test_other_project_quote_reports_busy_without_blocking_own_validation(job_setup):
    _, quotes, manager, llm, ids = job_setup
    entered, release = Event(), Event()
    original = llm.complete

    def block(node, messages):
        entered.set()
        assert release.wait(5)
        return original(node, messages)

    llm.complete = block
    snapshot, _ = start(quotes, manager, ids[0])

    async def disconnect():
        events = stream_events(manager.store, snapshot.job_id, 0)
        try:
            assert '"type":"start"' in await anext(events)
        finally:
            await events.aclose()

    try:
        assert entered.wait(2)
        asyncio.run(disconnect())
        assert manager.store.subscriber_count == 0
        quote = quotes.estimate(ids[1], RunRequest(action="run"))
        assert not quote.can_start
        assert "job_busy" in [issue.code for issue in quote.blocked_issues]
    finally:
        release.set()
        result = manager.wait(snapshot.job_id)
    assert result.stopped_at == "review1" and len(result.ran) == len(llm.calls) == 5
    assert quotes.estimate(ids[1], RunRequest(action="run")).can_start
