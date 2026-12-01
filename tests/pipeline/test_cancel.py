from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from novel2storyboard.pipeline.llm import FakeLLM, LLMError
from novel2storyboard.pipeline.review import confirm_review1
from novel2storyboard.pipeline.runner import rerun, run
from novel2storyboard.pipeline.store import BIBLE_DRAFT, PLAN_DRAFT, Status, board_key, chapter_key

YES = lambda _estimate: True


@pytest.mark.parametrize("needs_repair", [False, True])
def test_run_stops_after_saving_the_active_unit(fresh_store, config, full_replies, needs_repair):
    entered, release, stop = Event(), Event(), Event()
    replies = full_replies()
    if needs_repair:
        replies["n1"].insert(0, "不是 JSON")

    class BlockingLLM(FakeLLM):
        def complete(self, node, messages):
            if not self.calls:
                entered.set()
                assert release.wait(timeout=5), "测试没有放行正在运行的模型调用"
            return super().complete(node, messages)

    llm = BlockingLLM(replies)
    first, second = chapter_key(1), chapter_key(2)
    events = []

    def progress(key, phase):
        if phase == "done":
            assert fresh_store.exists(key)
            assert fresh_store.state(key).status == Status.AWAITING_REVIEW
        events.append((key, phase))

    with ThreadPoolExecutor(max_workers=1) as executor:
        job = executor.submit(
            run,
            fresh_store,
            llm,
            config,
            approve_cost=YES,
            on_progress=progress,
            should_cancel=stop.is_set,
        )
        try:
            if not entered.wait(timeout=1):
                job.result(timeout=5)
                pytest.fail("模型调用没有开始")
            stop.set()
            assert not job.done() and not fresh_store.exists(first)
        finally:
            release.set()
        report = job.result(timeout=5)

    assert report.stopped_at == "cancelled" and report.ran == [first]
    assert events == [(first, "start"), (first, "done")]
    assert len(llm.calls) == (2 if needs_repair else 1)
    assert not fresh_store.exists(second)
    assert fresh_store.state(second).status != Status.FAILED


@pytest.mark.parametrize("after_review1", [False, True])
def test_stop_at_last_unit_keeps_the_completed_stage_result(
    request,
    source,
    config,
    full_replies,
    after_review1,
):
    store = request.getfixturevalue("staged_store" if after_review1 else "fresh_store")
    last, gate = PLAN_DRAFT, "review1"
    if after_review1:
        assert confirm_review1(store, source, config).ok
        last, gate = board_key("E02"), "review2"
    stop = Event()

    def progress(key, phase):
        if (key, phase) == (last, "done"):
            stop.set()

    report = run(
        store,
        FakeLLM(full_replies()),
        config,
        approve_cost=YES,
        on_progress=progress,
        should_cancel=stop.is_set,
    )
    assert stop.is_set()
    assert report.stopped_at == gate and report.ran[-1] == last
    assert store.exists(last)


def test_rerun_cancelled_before_start_preserves_existing_artifact(staged_store, config):
    before = staged_store.path(BIBLE_DRAFT).read_bytes()
    state = staged_store.state(BIBLE_DRAFT)
    llm = FakeLLM({})
    events = []
    report = rerun(
        staged_store,
        BIBLE_DRAFT,
        llm,
        config,
        approve_cost=YES,
        on_progress=lambda *event: events.append(event),
        should_cancel=lambda: True,
    )
    assert report.stopped_at == "cancelled" and report.ran == []
    assert llm.calls == [] and events == []
    assert staged_store.path(BIBLE_DRAFT).read_bytes() == before
    assert staged_store.state(BIBLE_DRAFT) == state


def test_rerun_stop_after_start_finishes_the_only_unit(fresh_store, config, reply_text):
    stop = Event()
    first = chapter_key(1)

    def progress(_key, phase):
        if phase == "start":
            stop.set()

    report = rerun(
        fresh_store,
        first,
        FakeLLM({"n1": [reply_text("n1_ch01")]}),
        config,
        approve_cost=YES,
        on_progress=progress,
        should_cancel=stop.is_set,
    )
    assert stop.is_set() and report.ran == [first] and report.stopped_at == first
    assert fresh_store.state(first).status == Status.AWAITING_REVIEW


def test_run_failure_retains_previous_units_even_with_stop_requested(
    fresh_store, config, reply_text
):
    stop = Event()
    first, second = chapter_key(1), chapter_key(2)
    llm = FakeLLM({"n1": [reply_text("n1_ch01"), LLMError("测试中的网络故障")]})
    events = []

    def progress(key, phase):
        if (key, phase) == (second, "start"):
            stop.set()
        events.append((key, phase))

    report = run(
        fresh_store,
        llm,
        config,
        approve_cost=YES,
        on_progress=progress,
        should_cancel=stop.is_set,
    )
    assert report.stopped_at == second and "网络故障" in report.reason
    assert report.ran == [first]
    assert events == [(first, "start"), (first, "done"), (second, "start")]
    assert fresh_store.state(second).status == Status.FAILED
