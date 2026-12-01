"""订阅者一收到终态就读取概览，能看到最后一批产物和已释放的占用。"""

from pathlib import Path
from threading import Event

import pytest

from novel2storyboard.pipeline.llm import FakeLLM, LLMError
from novel2storyboard.server.app import create_app
from novel2storyboard.server.job_store import TERMINAL
from novel2storyboard.server.models import AdaptationParameters

ROOT = Path(__file__).parents[2]


@pytest.fixture
def setup(tmp_path, full_replies):
    llm = FakeLLM(full_replies())
    app = create_app(
        "token",
        app_data_dir=tmp_path / "应用数据",
        default_config_path=ROOT / "n2s.example.toml",
        available_keys=frozenset({"DEEPSEEK_API_KEY"}),
        client_factory=lambda _: llm,
    )
    projects = app.state.projects
    source = (ROOT / "tests/fixtures/pipeline/novel_3ch.txt").read_text(encoding="utf-8")
    pid = projects.create(
        "测试作品", projects.preview(source).preview_id, AdaptationParameters()
    ).project_id
    return app.state, llm, pid


@pytest.mark.parametrize(
    ("end_state", "chapters", "second_status"),
    [
        ("finished", 3, "awaiting_review"),
        ("cancelled", 1, "pending"),
        ("failed", 1, "failed"),
        ("interrupted", 3, "awaiting_review"),
    ],
)
def test_terminal_notification_sees_final_overview(
    setup, monkeypatch, end_state, chapters, second_status
):
    state, llm, pid = setup
    jobs = state.jobs
    if end_state == "failed":
        llm._replies["n1"][1] = LLMError("假模型第二章失败")
    elif end_state == "interrupted":
        save = jobs.store._save

        def fail_terminal(item):
            if item.snapshot.state in TERMINAL:
                raise OSError("无法将终态写入任务记录")
            save(item)

        monkeypatch.setattr(jobs.store, "_save", fail_terminal)

    original_complete = llm.complete
    entered, release = Event(), Event()

    def pause_first_call(node, messages):
        entered.set()
        if not release.wait(5):
            raise TimeoutError("测试未放行假模型")
        return original_complete(node, messages)

    monkeypatch.setattr(llm, "complete", pause_first_call)
    observed = []
    original_notify = jobs.store._notify

    def observe(job_id):
        # 模拟页面收到通知后立刻执行的概览读取，固定触发旧实现的发布窗口。
        if jobs.snapshot(job_id).state in TERMINAL:
            overview = state.snapshots.overview(pid)
            statuses = {unit.key: unit.status for unit in overview.units}
            count = len(state.snapshots.review1(pid).chapters)
            with state.projects.access.read(pid) as readable:
                observed.append(
                    (
                        overview.active_job_id,
                        state.quotes.is_busy(),
                        readable,
                        count,
                        statuses["n1/ch02"],
                    )
                )
        original_notify(job_id)

    monkeypatch.setattr(jobs.store, "_notify", observe)
    quote = state.quotes.estimate(pid, {"action": "run"})
    job = jobs.start(pid, quote.quote_id, "测试终态", False)
    try:
        assert entered.wait(2)
        if end_state == "cancelled":
            assert jobs.cancel(job.job_id).state == "stop_requested"
    finally:
        release.set()
    assert jobs.wait(job.job_id).state == end_state
    assert observed == [(None, False, True, chapters, second_status)]
    if end_state == "failed":
        failed = next(unit for unit in state.snapshots.overview(pid).units if unit.key == "n1/ch02")
        assert failed.status_label == "失败"
        assert jobs.snapshot(job.job_id).stopped_at == failed.key


def test_snapshot_refresh_error_does_not_reclassify_a_paid_result(setup, monkeypatch):
    state, llm, pid = setup
    quote = state.quotes.estimate(pid, {"action": "run"})

    def fail_refresh(_):
        # 首次发布成功时仍可启动，产物已经产生后的快照故障仅影响读侧。
        if llm.calls:
            raise OSError("快照写入失败")

    monkeypatch.setattr(state.jobs, "on_boundary", fail_refresh)
    job = state.jobs.start(pid, quote.quote_id, "快照故障", False)
    final = state.jobs.wait(job.job_id)
    assert final.state == "finished" and final.stopped_at == "review1"
    assert len(final.ran) == len(llm.calls) == 5
    assert final.spent_yuan > 0
