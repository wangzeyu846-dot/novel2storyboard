"""用真实磁盘验证去重、原子可见性和非阻塞故障边界。"""

import errno
import json
import os
from concurrent.futures import ThreadPoolExecutor

import pytest


def test_write_roundtrip_and_duplicate_no_touch(api, event_data, project_id, tmp_path, events_dir):
    writer = api.writer.ObservationWriter(tmp_path, project_id)
    data = event_data()
    assert not events_dir.exists()
    assert writer.record(data).status == "stored"
    target = events_dir / f"{data['eventId']}.json"
    before = (target.read_bytes(), target.stat().st_ino, target.stat().st_mtime_ns)
    assert writer.record(dict(reversed(list(data.items())))).status == "duplicate"
    assert before == (target.read_bytes(), target.stat().st_ino, target.stat().st_mtime_ns)
    assert json.loads(target.read_text())["requestCount"] == 3


def test_conflicting_id_keeps_first_bytes(api, event_data, project_id, tmp_path, events_dir):
    writer = api.writer.ObservationWriter(tmp_path, project_id)
    data = event_data()
    writer.record(data)
    target = events_dir / f"{data['eventId']}.json"
    before = target.read_bytes()
    assert writer.record(event_data(outcome="failed")).status == "conflict"
    assert target.read_bytes() == before
    assert writer.incomplete


def test_concurrent_conflicting_writers_never_overwrite(
    api, event_data, project_id, tmp_path, events_dir
):
    def write(number):
        return (
            api.writer.ObservationWriter(tmp_path, project_id)
            .record(event_data(elapsedMs=float(number)))
            .status
        )

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(write, range(12)))
    assert results.count("stored") == 1
    assert results.count("conflict") == 11
    events = api.reader.read_events(tmp_path, project_id).events
    assert sum(event.event_type == "logical_call_finished" for event in events) == 1
    assert sum(event.event_type == "recording_gap" for event in events) == 11


def test_file_is_fsynced_before_atomic_publish(
    api, event_data, project_id, tmp_path, events_dir, monkeypatch
):
    native = api.files.rename_exclusive
    real_fsync = os.fsync
    synced = set()

    def fsync(fd):
        real_fsync(fd)
        synced.add(os.fstat(fd).st_ino)

    def publish(parent, temporary, target):
        assert not (events_dir / target).exists()
        file = events_dir / temporary
        assert file.stat().st_ino in synced
        assert json.loads(file.read_text())["requestCount"] == 3
        native(parent, temporary, target)

    monkeypatch.setattr(api.files.os, "fsync", fsync)
    monkeypatch.setattr(api.files, "rename_exclusive", publish)
    assert (
        api.writer.ObservationWriter(tmp_path, project_id).record(event_data()).status == "stored"
    )


@pytest.mark.parametrize("phase", ["mkdir", "write", "fsync", "rename_exclusive"])
@pytest.mark.parametrize("error_number", [errno.EACCES, errno.ENOSPC])
def test_io_failures_are_bounded_and_private(
    api, event_data, project_id, tmp_path, events_dir, monkeypatch, capsys, phase, error_number
):
    calls = []
    owner = api.files if phase == "rename_exclusive" else api.files.os

    def fail(*args, **kwargs):
        calls.append(1)
        raise OSError(error_number, "不能泄露的异常全文与虚构密钥")

    monkeypatch.setattr(owner, phase, fail)
    writer = api.writer.ObservationWriter(tmp_path, project_id)
    result = writer.record(event_data())
    assert result.status == "unavailable" and writer.incomplete
    assert len(calls) == 1
    assert not list(events_dir.glob("*.json"))
    assert "不能泄露" not in repr(result)
    assert capsys.readouterr() == ("", "")


def test_partial_write_never_published_and_next_success_reports_gap(
    api, event_data, project_id, tmp_path, events_dir, monkeypatch
):
    real_write = os.write
    calls = []

    def partial(fd, content):
        calls.append(1)
        if len(calls) == 1:
            return real_write(fd, content[:8])
        raise OSError(errno.ENOSPC, "磁盘已满")

    writer = api.writer.ObservationWriter(tmp_path, project_id)
    with monkeypatch.context() as patch:
        patch.setattr(api.files.os, "write", partial)
        assert writer.record(event_data()).status == "unavailable"
    assert not list(events_dir.glob("*.json"))
    assert writer.record(event_data()).status == "stored"
    events = api.reader.read_events(tmp_path, project_id).events
    assert {e.event_type for e in events} == {"logical_call_finished", "recording_gap"}
    assert writer.incomplete


def test_zero_length_write_gives_up(api, event_data, project_id, tmp_path, monkeypatch):
    monkeypatch.setattr(api.files.os, "write", lambda *args: 0)
    assert (
        api.writer.ObservationWriter(tmp_path, project_id).record(event_data()).status
        == "unavailable"
    )


def test_invalid_data_and_wrong_project_do_not_create_directories(
    api, event_data, project_id, tmp_path
):
    root = tmp_path / "missing"
    writer = api.writer.ObservationWriter(root, project_id)
    assert writer.record(event_data(apiKey="虚构密钥")).status == "invalid"
    assert (
        writer.record(event_data(projectId="44444444-4444-4444-8444-444444444444")).status
        == "invalid"
    )
    assert not root.exists()


def test_null_recorder_is_default_and_has_no_io(api, event_data, tmp_path, monkeypatch):
    def forbid(*args, **kwargs):
        pytest.fail("空记录器不应访问磁盘")

    monkeypatch.setattr(api.files.os, "open", forbid)
    assert api.writer.DEFAULT_RECORDER.record(event_data()).status == "disabled"
    assert not api.writer.DEFAULT_RECORDER.incomplete


def test_serializer_failure_does_not_escape(api, event_data, project_id, tmp_path, monkeypatch):
    def fail(*args):
        raise ValueError("不能泄露的序列化错误")

    monkeypatch.setattr(api.writer, "encode_event", fail)
    result = api.writer.ObservationWriter(tmp_path / "missing", project_id).record(event_data())
    assert result.status == "invalid" and not (tmp_path / "missing").exists()


def test_late_competing_file_wins_without_overwrite(
    api, event_data, project_id, tmp_path, events_dir, monkeypatch
):
    native = api.files.rename_exclusive
    first = api.models.encode_event(api.models.parse_event(event_data(outcome="failed")))

    def publish(parent, temporary, target):
        if target == event_data()["eventId"] + ".json":
            (events_dir / target).write_bytes(first)
        native(parent, temporary, target)

    monkeypatch.setattr(api.files, "rename_exclusive", publish)
    writer = api.writer.ObservationWriter(tmp_path, project_id)
    assert writer.record(event_data()).status == "conflict"
    assert (events_dir / f"{event_data()['eventId']}.json").read_bytes() == first
    assert not list(events_dir.glob(".pending-*"))


def test_directory_fsync_failure_keeps_published_event(
    api, event_data, project_id, tmp_path, events_dir, monkeypatch
):
    import stat

    real_fsync = os.fsync

    def fsync(fd):
        if stat.S_ISDIR(os.fstat(fd).st_mode):
            raise OSError(errno.EIO, "目录刷盘失败")
        real_fsync(fd)

    monkeypatch.setattr(api.files.os, "fsync", fsync)
    writer = api.writer.ObservationWriter(tmp_path, project_id)
    assert writer.record(event_data()).status == "unavailable"
    assert writer.incomplete
    assert len(list(events_dir.glob("*.json"))) == 1


def test_gap_failure_does_not_turn_success_into_failure(
    api, event_data, project_id, tmp_path, monkeypatch
):
    writer = api.writer.ObservationWriter(tmp_path, project_id)
    with monkeypatch.context() as patch:
        patch.setattr(api.files.os, "write", lambda *args: 0)
        assert writer.record(event_data()).status == "unavailable"
    native = api.files.rename_exclusive
    calls = []

    def publish(parent, temporary, target):
        calls.append(1)
        if len(calls) == 2:
            raise OSError(errno.ENOSPC, "缺口写入失败")
        native(parent, temporary, target)

    monkeypatch.setattr(api.files, "rename_exclusive", publish)
    assert writer.record(event_data()).status == "stored"
    assert writer.incomplete and len(calls) == 2


def test_last_conflict_persists_gap_for_next_reader(api, event_data, project_id, tmp_path):
    writer = api.writer.ObservationWriter(tmp_path, project_id)
    assert writer.record(event_data()).status == "stored"
    assert writer.record(event_data(outcome="failed")).status == "conflict"
    result = api.reader.read_events(tmp_path, project_id)
    assert result.state == "partial"
    gap = next(event for event in result.events if event.event_type == "recording_gap")
    assert gap.reason == "id_conflict" and gap.dropped_count == 1


@pytest.mark.parametrize(
    "change",
    [
        {"source": "desktop"},
        {"recordingSessionId": "55555555-5555-4555-8555-555555555555"},
        {"producerVersion": "0.2.0"},
    ],
)
def test_writer_binds_context_and_never_relabels_gap(
    api, event_data, project_id, tmp_path, monkeypatch, change
):
    writer = api.writer.ObservationWriter(tmp_path, project_id)
    with monkeypatch.context() as patch:
        patch.setattr(api.files.os, "write", lambda *args: 0)
        assert writer.record(event_data()).status == "unavailable"
    assert writer.record(event_data(**change)).status == "invalid"
    assert writer.record(event_data()).status == "stored"
    gaps = [
        event
        for event in api.reader.read_events(tmp_path, project_id).events
        if event.event_type == "recording_gap"
    ]
    assert len(gaps) == 1 and gaps[0].dropped_count == 1
    assert (
        gaps[0].source == "fixture"
        and gaps[0].recording_session_id == event_data()["recordingSessionId"]
    )


def test_unbound_invalid_input_keeps_only_in_memory_hint(api, event_data, project_id, tmp_path):
    writer = api.writer.ObservationWriter(tmp_path, project_id)
    assert writer.record(event_data(apiKey="不能归属的非法输入")).status == "invalid"
    assert writer.record(event_data()).status == "stored"
    result = api.reader.read_events(tmp_path, project_id)
    assert writer.incomplete and len(result.events) == 1


def test_constructed_invalid_model_never_warns_or_escapes(
    api, event_data, project_id, tmp_path, capsys
):
    import warnings

    valid = api.models.parse_event(event_data("batch_started"))
    invalid = valid.model_copy(update={"batch_id": {"secret": "私密哨兵"}})
    writer = api.writer.ObservationWriter(tmp_path / "missing", project_id)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert writer.record(invalid).status == "invalid"
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        assert writer.record(invalid).status == "invalid"
    assert not caught and capsys.readouterr() == ("", "")


@pytest.mark.parametrize("root_kind", ["relative", "traversal"])
def test_unsafe_roots_are_rejected(api, event_data, project_id, tmp_path, root_kind):
    from pathlib import Path

    root = Path("relative") if root_kind == "relative" else tmp_path / ".." / "escape"
    assert (
        api.writer.ObservationWriter(root, project_id).record(event_data()).status == "unavailable"
    )
    assert api.reader.read_events(root, project_id).state == "unavailable"
