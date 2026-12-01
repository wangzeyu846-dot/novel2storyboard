"""隔离桌面入口的批次及终态观察验证。"""

from pathlib import Path

import pytest

from novel2storyboard.pipeline.llm import FakeLLM
from novel2storyboard.server.jobs import JobManager
from novel2storyboard.server.models import AdaptationParameters, RunRequest
from novel2storyboard.server.projects import ProjectService
from novel2storyboard.server.quotes import QuoteService


@pytest.fixture
def job_setup(tmp_path, full_replies):
    root = Path(__file__).parents[2]
    projects = ProjectService(tmp_path / "应用", root / "n2s.example.toml")
    text = (root / "tests/fixtures/pipeline/novel_3ch.txt").read_text()
    project = projects.create("隔离作品", projects.preview(text).preview_id, AdaptationParameters())
    quotes = QuoteService(projects, available_keys=frozenset({"DEEPSEEK_API_KEY"}))
    llm = FakeLLM(full_replies())
    return (
        projects,
        quotes,
        JobManager(quotes, client_factory=lambda _: llm),
        llm,
        [project.project_id],
    )


def start(quotes, manager, project_id):
    quote = quotes.estimate(project_id, RunRequest(action="run"))
    return manager.start(project_id, quote.quote_id, "请求一", False), quote


def test_desktop_job_records_one_batch_and_exactly_five_simulated_responses(job_setup):
    from novel2storyboard.observations.reader import read_events

    projects, quotes, manager, llm, ids = job_setup
    snapshot, quote = start(quotes, manager, ids[0])
    assert manager.wait(snapshot.job_id).state == "finished"
    manager.start(ids[0], quote.quote_id, "请求一", False)
    captured = read_events(projects.root, ids[0])
    assert captured.state == "ok"
    batches = [e for e in captured.events if e.event_type == "batch_started"]
    responses = [e for e in captured.events if e.event_type == "response_recorded"]
    saved = [e for e in captured.events if e.event_type == "generation_finished"]
    assert len(batches) == 1 and batches[0].job_id == snapshot.job_id
    assert len(responses) == len(saved) == len(llm.calls) == 5
    assert all(e.source == "fixture" and e.execution_mode == "simulated" for e in responses)
    assert all(e.artifact_saved and e.outcome == "saved" for e in saved)
    assert len({e.legacy_call for e in responses}) == 5


def test_terminal_job_write_failure_keeps_batch_unknown(job_setup, monkeypatch):
    from novel2storyboard.observations.reader import read_events

    projects, quotes, manager, llm, ids = job_setup
    original = manager.store._save

    def fail_terminal(item):
        if item.snapshot.state == "finished":
            raise OSError("终态写入失败")
        original(item)

    monkeypatch.setattr(manager.store, "_save", fail_terminal)
    snapshot, _ = start(quotes, manager, ids[0])
    assert manager.wait(snapshot.job_id).state == "interrupted"
    events = read_events(projects.root, ids[0]).events
    assert len(llm.calls) == 5
    assert len([e for e in events if e.event_type == "generation_finished"]) == 5
    assert len([e for e in events if e.event_type == "batch_started"]) == 1
    assert not [e for e in events if e.event_type == "batch_finished"]
