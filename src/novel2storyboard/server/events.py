"""订阅先建立再读取回放，断开订阅不会改变任务。"""

import asyncio
from collections.abc import AsyncIterator

from novel2storyboard.server.job_store import TERMINAL, JobStore


async def stream_events(
    store: JobStore, job_id: str, after_seq: int, *, heartbeat_seconds: float = 15
) -> AsyncIterator[str]:
    signal, loop = asyncio.Event(), asyncio.get_running_loop()
    store.subscribe(job_id, loop, signal)
    try:
        while True:
            signal.clear()
            for message in store.messages(job_id, after_seq):
                snapshot = message.event.snapshot if message.kind == "event" else message.snapshot
                after_seq = snapshot.last_seq
                yield f"id: {after_seq}\ndata: {message.model_dump_json(by_alias=True)}\n\n"
            current = store.get(job_id).snapshot
            if current.state in TERMINAL and after_seq >= current.last_seq:
                return
            try:
                await asyncio.wait_for(signal.wait(), timeout=heartbeat_seconds)
            except TimeoutError:
                yield ": heartbeat\n\n"
    finally:
        store.unsubscribe(job_id, loop, signal)
