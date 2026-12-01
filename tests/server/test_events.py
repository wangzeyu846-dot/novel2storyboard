"""验证事件有序、重连、保留上限及异常重启。"""

import asyncio

from novel2storyboard.server.events import stream_events
from novel2storyboard.server.job_store import JobRecord, JobStore
from novel2storyboard.server.models import JobSnapshot


def record(index=0):
    return JobRecord(
        request_id=f"请求{index}",
        quote_id=f"报价{index}",
        force=False,
        snapshot=JobSnapshot(
            job_id=f"00000000-0000-0000-0000-{index:012d}",
            project_id="作品",
            action="run",
            state="starting",
            current_key=None,
            last_seq=0,
            ran=[],
            skipped=[],
            spent_yuan=0,
            stopped_at=None,
            message="准备运行。",
            issues=[],
        ),
    )


def test_bounded_replay_snapshot_and_interrupted_recovery(tmp_path):
    store = JobStore(tmp_path)
    item = record()
    store.add(item)
    key = item.snapshot.job_id
    for i in range(2005):
        store.update(key, "start", state="running", message=f"步骤{i}")
    assert len(store.get(key).events) == 2000
    assert len(JobRecord.model_validate_json((tmp_path / f"{key}.json").read_text()).events) == 2000
    assert store.messages(key, 2003)[0].event.seq == 2004
    assert store.messages(key, 0)[0].kind == "snapshot"
    restarted = JobStore(tmp_path)
    snapshot = restarted.get(key).snapshot
    assert snapshot.state == "interrupted" and snapshot.last_seq == 2006
    assert restarted.messages(key, 2005)[0].kind == "snapshot"
    for i in range(1, 23):
        other = record(i)
        other.snapshot.state = "finished"
        restarted.add(other)
    assert len(restarted.records) == 20 and len(list(tmp_path.glob("*.json"))) == 20


def test_multiple_subscribers_disconnect_and_atomic_replay(tmp_path):
    async def exercise():
        store = JobStore(tmp_path)
        store.add(record())
        key = record().snapshot.job_id
        first = stream_events(store, key, 0, heartbeat_seconds=0.02)
        second = stream_events(store, key, 0, heartbeat_seconds=0.02)
        assert '"snapshot"' in await anext(first)
        assert '"snapshot"' in await anext(second)
        assert store.subscriber_count == 2
        store.update(key, "start", state="running")
        assert '"seq":1' in await anext(first)
        assert '"seq":1' in await anext(second)
        await first.aclose()
        assert store.subscriber_count == 1 and store.get(key).snapshot.state == "running"
        assert await anext(second) == ": heartbeat\n\n"
        store.update(key, "done", ran=["n1/ch01"])
        store.update(key, "finished", state="finished")
        assert '"seq":2' in await anext(second)
        assert '"seq":3' in await anext(second)
        try:
            await anext(second)
            assert False, "终态之后结束订阅"
        except StopAsyncIteration:
            pass
        assert store.subscriber_count == 0

    asyncio.run(exercise())
