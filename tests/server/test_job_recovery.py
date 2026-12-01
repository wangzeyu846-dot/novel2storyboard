"""用隔离目录和假模型复现任务历史的重启与写入边界。"""

import os
import shutil
from pathlib import Path
from threading import Event

import pytest

from novel2storyboard.pipeline.llm import FakeLLM
from novel2storyboard.pipeline.store import RunStore
from novel2storyboard.server.errors import ServiceError
from novel2storyboard.server.job_store import JobRecord, JobStore
from novel2storyboard.server.jobs import JobManager
from novel2storyboard.server.models import AdaptationParameters, JobSnapshot, RunRequest
from novel2storyboard.server.projects import ProjectService
from novel2storyboard.server.quotes import QuoteService

ROOT = Path(__file__).parents[2]
CONFIG = ROOT / "n2s.example.toml"


def history(number, *, project_id="作品", state="finished", spent=0.0):
    return JobRecord(
        request_id=f"历史请求{number}",
        quote_id=f"历史报价{number}",
        force=False,
        snapshot=JobSnapshot(
            job_id=f"00000000-0000-0000-0000-{number:012d}",
            project_id=project_id,
            action="run",
            state=state,
            current_key=None,
            last_seq=0,
            ran=[],
            skipped=[],
            spent_yuan=spent,
            stopped_at=None,
            message="任务历史。",
            issues=[],
        ),
    )


def quotes_at(directory):
    projects = ProjectService(directory, CONFIG)
    return QuoteService(projects, available_keys=frozenset({"DEEPSEEK_API_KEY"}))


def create_project(quotes):
    text = (ROOT / "tests/fixtures/pipeline/novel_3ch.txt").read_text(encoding="utf-8")
    projects = quotes.projects
    return projects.create("测试作品", projects.preview(text).preview_id, AdaptationParameters())


def test_restart_restores_call_cost_paid_before_the_unit_was_saved(tmp_path, full_replies):
    live, crashed = tmp_path / "运行", tmp_path / "重启"
    quotes = quotes_at(live)
    project = create_project(quotes)
    run_store = RunStore(live / "projects" / project.project_id)
    run_store.record_call("历史", {"kind": "call", "cost": 0.25})
    retry_entered, release = Event(), Event()
    replies = full_replies()
    replies["n1"].insert(0, "需要重试的内容")

    class BlockingRetry(FakeLLM):
        def complete(self, node, messages):
            if len(self.calls) == 1:
                retry_entered.set()
                assert release.wait(5), "测试没有放行当前产物的重试"
            return super().complete(node, messages)

    manager = JobManager(quotes, client_factory=lambda _: BlockingRetry(replies))
    estimate = quotes.estimate(project.project_id, RunRequest(action="run"))
    live_job = manager.start(project.project_id, estimate.quote_id, "本次请求", False)
    try:
        assert retry_entered.wait(5)
        running = manager.snapshot(live_job.job_id)
        assert running.state == "running" and running.ran == [] and running.spent_yuan == 0
        spent = run_store.total_cost() - 0.25
        assert spent > 0
        # 此时调用日志已记账，产物和完成事件尚未写入。复制这一刻的磁盘状态模拟强杀。
        shutil.copytree(live, crashed)
        manager.cancel(live_job.job_id)
    finally:
        release.set()
        manager.wait(live_job.job_id)

    restart_quotes = quotes_at(crashed)

    def fail_if_started(_):
        pytest.fail("重启不得自动调用模型")

    restarted = JobManager(restart_quotes, client_factory=fail_if_started)
    recovered = restarted.snapshot(live_job.job_id)
    assert recovered.state == "interrupted" and recovered.ran == []
    assert recovered.spent_yuan == pytest.approx(spent)
    assert recovered.last_seq == running.last_seq + 1

    later_run_store = RunStore(crashed / "projects" / project.project_id)
    later_run_store.record_call("后来运行", {"kind": "call", "cost": 0.75})
    restarted_again = JobManager(restart_quotes, client_factory=fail_if_started)
    assert restarted_again.snapshot(live_job.job_id) == recovered


def test_restart_of_a_legacy_task_keeps_spent_with_an_explanation(tmp_path):
    item = history(1, state="running", spent=0.12)
    path = tmp_path / f"{item.snapshot.job_id}.json"
    path.write_text(
        item.model_dump_json(exclude={"spent_before", "creation_order"}), encoding="utf-8"
    )
    recovered = JobStore(tmp_path).get(item.snapshot.job_id).snapshot
    assert recovered.state == "interrupted" and recovered.spent_yuan == 0.12
    assert "以中断前记录为准" in recovered.message


def test_restart_caps_an_unwritten_terminal_at_the_next_same_project_job(
    tmp_path, monkeypatch, full_replies
):
    quotes = quotes_at(tmp_path)
    project = create_project(quotes)
    run_store = RunStore(tmp_path / "projects" / project.project_id)
    llm = FakeLLM(full_replies())
    manager = JobManager(quotes, client_factory=lambda _: llm)
    prior = history(1, project_id=project.project_id).model_copy(update={"spent_before": 0.0})
    manager.store.add(prior)
    save = manager.store._save

    def fail_first_task_terminal(item):
        if item.request_id == "前一次" and item.snapshot.last_seq >= 2:
            raise OSError("测试中前一次任务文件无法保存完成事件和终态")
        save(item)

    monkeypatch.setattr(manager.store, "_save", fail_first_task_terminal)
    estimate = quotes.estimate(project.project_id, RunRequest(action="run"))
    first = manager.start(project.project_id, estimate.quote_id, "前一次", False)
    assert manager.wait(first.job_id).state == "interrupted" and len(llm.calls) == 1
    first_path = manager.store.root / f"{first.job_id}.json"
    assert JobRecord.model_validate_json(first_path.read_bytes()).snapshot.state == "running"
    first_spent = run_store.total_cost()
    assert first_spent > 0

    other_project = history(2).model_copy(update={"spent_before": 3.0})
    manager.store.add(other_project)
    estimate = quotes.estimate(project.project_id, RunRequest(action="run"))
    second = manager.start(project.project_id, estimate.quote_id, "后一次", False)
    completed = manager.wait(second.job_id)
    assert completed.state == "finished" and completed.spent_yuan > 0 and len(llm.calls) == 5
    all_spent = run_store.total_cost()
    assert all_spent == pytest.approx(first_spent + completed.spent_yuan)
    later = history(3, project_id=project.project_id).model_copy(update={"spent_before": all_spent})
    manager.store.add(later)

    # 文件修改时间可能晚于后一次任务，创建顺序不能依赖快照更新时间。
    second_path = manager.store.root / f"{second.job_id}.json"
    bumped = second_path.stat().st_mtime_ns + 1000
    os.utime(first_path, ns=(bumped, bumped))
    reopened = JobManager(quotes)
    recovered = reopened.snapshot(first.job_id)
    assert recovered.state == "interrupted" and recovered.spent_yuan == pytest.approx(first_spent)
    assert reopened.snapshot(second.job_id) == completed
    assert JobManager(quotes).snapshot(first.job_id) == recovered


@pytest.mark.parametrize("dangling", [False, True])
def test_bad_history_link_is_isolated_and_left_intact(tmp_path, dangling):
    root = tmp_path / "任务"
    original = JobStore(root)
    valid = history(1)
    original.add(valid)
    linked = history(2)
    target = tmp_path / "目标.json"
    if not dangling:
        target.write_text(linked.model_dump_json(), encoding="utf-8")
    link = root / f"{linked.snapshot.job_id}.json"
    link.symlink_to(target)

    reopened = JobStore(root)
    assert reopened.get(valid.snapshot.job_id).snapshot == valid.snapshot
    with pytest.raises(ServiceError) as caught:
        reopened.get(linked.snapshot.job_id)
    assert caught.value.issues[0].code == "job_not_found"
    assert link.is_symlink() and link.readlink() == target
    if not dangling:
        assert target.read_text(encoding="utf-8") == linked.model_dump_json()


def test_history_unlink_failure_does_not_leave_the_new_task_waiting(
    tmp_path, monkeypatch, full_replies
):
    quotes = quotes_at(tmp_path)
    project = create_project(quotes)
    llm = FakeLLM(full_replies())
    manager = JobManager(quotes, client_factory=lambda _: llm)
    for number in range(20):
        manager.store.add(history(number))

    oldest = manager.store.root / f"{history(0).snapshot.job_id}.json"
    unlink = Path.unlink

    def refuse_old_history(path, *args, **kwargs):
        if path == oldest:
            raise PermissionError("测试中旧任务文件无法清理")
        return unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", refuse_old_history)
    estimate = quotes.estimate(project.project_id, RunRequest(action="run"))
    started = manager.start(project.project_id, estimate.quote_id, "新请求", False)
    finished = manager.wait(started.job_id)
    assert finished.state == "finished" and len(llm.calls) == 5
    assert manager.start(project.project_id, estimate.quote_id, "新请求", False) == finished
    assert len(llm.calls) == 5
    assert len(manager.store.records) == 20 and oldest.is_file()
    assert set(JobStore(manager.store.root).records) == set(manager.store.records)
