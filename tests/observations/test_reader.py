"""读端不恢复、不迁移、不创建目录；损坏与缺失都有明确结果。"""

import json
import os

import pytest


def test_nonexistent_root_and_project_are_zero_write(api, project_id, tmp_path):
    before = list(tmp_path.rglob("*"))
    for root in (tmp_path, tmp_path / "missing"):
        result = api.reader.read_events(root, project_id)
        assert result.state == "unrecorded" and result.events == ()
    assert list(tmp_path.rglob("*")) == before


def test_reader_reports_half_written_temporary_without_cleaning(
    api, project_id, events_dir, tmp_path
):
    events_dir.mkdir(parents=True)
    half = events_dir / ".pending-33333333-3333-4333-8333-333333333333"
    half.write_bytes(b'{"schemaVersion":')
    before = half.read_bytes()
    result = api.reader.read_events(tmp_path, project_id)
    assert result.state == "partial" and result.events == () and result.invalid_count == 1
    assert half.read_bytes() == before


@pytest.mark.parametrize(
    "damage",
    ["bad_json", "bad_version", "wrong_project", "wrong_id", "unknown_field", "duplicate_json_key"],
)
def test_bad_record_is_isolated_and_not_repaired(
    api, event_data, project_id, events_dir, tmp_path, damage
):
    writer = api.writer.ObservationWriter(tmp_path, project_id)
    writer.record(event_data())
    data = event_data(eventId="44444444-4444-4444-8444-444444444444")
    target = events_dir / f"{data['eventId']}.json"
    if damage == "bad_version":
        data["schemaVersion"] = 9
    if damage == "wrong_project":
        data["projectId"] = "55555555-5555-4555-8555-555555555555"
    if damage == "wrong_id":
        data["eventId"] = event_data()["eventId"]
    if damage == "unknown_field":
        data["reply"] = "不得读取成事件的正文"
    content = json.dumps(data).encode()
    if damage == "bad_json":
        content = b"{"
    if damage == "duplicate_json_key":
        content = content.replace(b'"schemaVersion": 1', b'"schemaVersion": 2,"schemaVersion": 1')
    target.write_bytes(content)
    result = api.reader.read_events(tmp_path, project_id)
    assert result.state == "partial" and len(result.events) == 1 and result.invalid_count == 1
    assert target.read_bytes() == content


def test_empty_directory_is_empty_without_writes(api, project_id, tmp_path, events_dir):
    events_dir.mkdir(parents=True)
    stamp = events_dir.stat().st_mtime_ns
    result = api.reader.read_events(tmp_path, project_id)
    assert result.state == "empty" and result.events == ()
    assert events_dir.stat().st_mtime_ns == stamp


@pytest.mark.parametrize("component", ["root", "observations", "project", "event"])
def test_reader_and_writer_reject_symlinks(
    api, event_data, project_id, tmp_path, events_dir, component
):
    outside = tmp_path / "outside"
    outside.mkdir()
    root = tmp_path / "root"
    root.mkdir()
    if component == "root":
        root = tmp_path / "alias"
        root.symlink_to(outside)
    elif component == "observations":
        (root / "observations").symlink_to(outside)
    else:
        projects = root / "observations/v1/projects"
        projects.mkdir(parents=True)
        if component == "project":
            (projects / project_id).symlink_to(outside)
        else:
            directory = projects / project_id / "events"
            directory.mkdir(parents=True)
            (outside / "secret").write_bytes("不能覆盖或回传".encode())
            (directory / f"{event_data()['eventId']}.json").symlink_to(outside / "secret")
    before = {p.name: p.read_bytes() for p in outside.iterdir() if p.is_file()}
    assert (
        api.writer.ObservationWriter(root, project_id).record(event_data()).status == "unavailable"
    )
    assert api.reader.read_events(root, project_id).state in {"unavailable", "partial"}
    assert {p.name: p.read_bytes() for p in outside.iterdir() if p.is_file()} == before


def test_hardlink_and_fifo_rejected(api, event_data, project_id, tmp_path, events_dir):
    events_dir.mkdir(parents=True)
    outside = tmp_path / "original"
    outside.write_text(json.dumps(event_data()))
    os.link(outside, events_dir / f"{event_data()['eventId']}.json")
    os.mkfifo(events_dir / "44444444-4444-4444-8444-444444444444.json")
    result = api.reader.read_events(tmp_path, project_id)
    assert result.state == "partial" and result.invalid_count == 2 and not result.events
    assert (
        api.writer.ObservationWriter(tmp_path, project_id).record(event_data()).status
        == "unavailable"
    )


@pytest.mark.parametrize("bad_id", ["../escape", "/absolute", "", "x\\y", "not-a-uuid"])
def test_invalid_project_never_touches_disk(api, event_data, tmp_path, bad_id):
    root = tmp_path / "missing"
    assert api.writer.ObservationWriter(root, bad_id).record(event_data()).status == "invalid"
    assert api.reader.read_events(root, bad_id).state == "unavailable"
    assert not root.exists()


def test_size_limit_reports_unavailable_not_truncated_total(
    api, event_data, project_id, tmp_path, events_dir
):
    events_dir.mkdir(parents=True)
    target = events_dir / f"{event_data()['eventId']}.json"
    target.write_bytes(b" " * (64 * 1024 + 1))
    result = api.reader.read_events(tmp_path, project_id)
    assert result.state == "partial" and result.invalid_count == 1 and not result.events


@pytest.mark.parametrize("limit", ["MAX_EVENTS", "MAX_TOTAL_BYTES"])
def test_capture_limits_return_no_truncated_total(
    api, event_data, project_id, tmp_path, monkeypatch, limit
):
    writer = api.writer.ObservationWriter(tmp_path, project_id)
    assert writer.record(event_data()).status == "stored"
    assert (
        writer.record(event_data(eventId="44444444-4444-4444-8444-444444444444")).status == "stored"
    )
    monkeypatch.setattr(api.files, limit, 1)
    result = api.reader.read_events(tmp_path, project_id)
    assert result.state == "unavailable" and not result.events


def test_capture_rejects_directory_change(
    api, event_data, project_id, tmp_path, events_dir, monkeypatch
):
    api.writer.ObservationWriter(tmp_path, project_id).record(event_data())
    real_read = api.files.read_file

    def read(parent, name):
        result = real_read(parent, name)
        (events_dir / ".pending-new").write_bytes(b"{")
        return result

    monkeypatch.setattr(api.files, "read_file", read)
    assert api.reader.read_events(tmp_path, project_id).state == "unavailable"


def test_reader_permission_failure_does_not_write_or_raise(api, project_id, tmp_path, monkeypatch):
    import errno

    def fail(*args, **kwargs):
        raise PermissionError(errno.EACCES, "不能向外泄露")

    monkeypatch.setattr(api.files.os, "open", fail)
    result = api.reader.read_events(tmp_path, project_id)
    assert result.state == "unavailable" and result.events == ()
    assert "不能向外泄露" not in repr(result)


@pytest.mark.parametrize("encoding", ["utf-16", "utf-32"])
def test_non_utf8_records_are_isolated(api, event_data, project_id, tmp_path, events_dir, encoding):
    events_dir.mkdir(parents=True)
    target = events_dir / f"{event_data()['eventId']}.json"
    target.write_bytes(json.dumps(event_data()).encode(encoding))
    result = api.reader.read_events(tmp_path, project_id)
    assert result.state == "partial" and result.invalid_count == 1 and not result.events
