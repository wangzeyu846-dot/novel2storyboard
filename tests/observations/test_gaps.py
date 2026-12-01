"""缺口记录自身也必须去重，不能把不确定写入误说成确定丢失。"""

import errno
import os
import stat


def test_gap_directory_fsync_failure_reuses_same_event(
    api, event_data, project_id, tmp_path, monkeypatch
):
    writer = api.writer.ObservationWriter(tmp_path, project_id)
    with monkeypatch.context() as patch:
        patch.setattr(api.files.os, "write", lambda *args: 0)
        assert writer.record(event_data()).status == "unavailable"
    real_fsync = os.fsync
    directories = []

    def fsync(fd):
        if stat.S_ISDIR(os.fstat(fd).st_mode):
            directories.append(1)
            if len(directories) == 2:
                raise OSError(errno.EIO, "缺口已发布但目录刷盘失败")
        real_fsync(fd)

    with monkeypatch.context() as patch:
        patch.setattr(api.files.os, "fsync", fsync)
        assert writer.record(event_data()).status == "stored"
    first = api.reader.read_events(tmp_path, project_id).events
    first_gap = next(event for event in first if event.event_type == "recording_gap")
    assert (
        writer.record(event_data(eventId="44444444-4444-4444-8444-444444444444")).status == "stored"
    )
    gaps = [
        event
        for event in api.reader.read_events(tmp_path, project_id).events
        if event.event_type == "recording_gap"
    ]
    assert len(gaps) == 1 and gaps[0] == first_gap and gaps[0].dropped_count == 1


def test_different_failure_reasons_are_not_relabelled(
    api, event_data, project_id, tmp_path, monkeypatch
):
    writer = api.writer.ObservationWriter(tmp_path, project_id)
    with monkeypatch.context() as patch:
        patch.setattr(api.files.os, "write", lambda *args: 0)
        assert writer.record(event_data()).status == "unavailable"

    def fail(*args):
        raise ValueError("序列化失败")

    with monkeypatch.context() as patch:
        patch.setattr(api.writer, "encode_event", fail)
        assert writer.record(event_data()).status == "invalid"
    assert writer.record(event_data()).status == "stored"
    gap = next(
        event
        for event in api.reader.read_events(tmp_path, project_id).events
        if event.event_type == "recording_gap"
    )
    assert gap.reason == "mixed_failures" and gap.dropped_count == 2
