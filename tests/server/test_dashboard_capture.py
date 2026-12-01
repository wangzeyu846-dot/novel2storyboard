"""看板捕获只读；坏作品、链接、超限和忙状态不污染其余作品。"""

import json
from types import SimpleNamespace
from uuid import uuid4

import pytest

from novel2storyboard.server.project_access import EXAMPLE_ID, ProjectAccess
from novel2storyboard.server.project_index import IndexStore


def service(projects):
    from novel2storyboard.server.dashboard_service import DashboardService

    return DashboardService(projects)


def test_missing_root_is_never_created(tmp_path):
    root = tmp_path / "从未存在"
    projects = SimpleNamespace(
        root=root, index=IndexStore(root), access=ProjectAccess(), example=None
    )
    result = service(projects).all()
    assert result.projects == ()
    assert result.aggregate.historical["responses"].state == "unrecorded"
    assert not root.exists()


def test_snapshot_and_statistics_never_write_or_recover(
    review2_storage_case, storage_bytes, monkeypatch
):
    from novel2storyboard.server import storage

    projects, store, *_ = review2_storage_case

    def forbidden(*args, **kwargs):
        pytest.fail("看板不得写入、恢复、读取缓存或刷新项目")

    monkeypatch.setattr(storage, "recover_changes", forbidden)
    monkeypatch.setattr(projects, "_refresh", forbidden)
    monkeypatch.setattr(projects, "list", forbidden)
    before = storage_bytes(projects.root)
    report = service(projects).project(store.root.name)
    assert report.current["planned_episodes"].value == 2
    assert report.current["needs_human"].value == 0
    assert report.current["approval_rate"].value == 0
    assert report.recorded["author_saves"].state == "unrecorded"
    assert storage_bytes(projects.root) == before
    assert not (projects.root / "observations").exists()


def test_effective_approval_reuses_in_memory_rules(
    review2_storage_case, source, config, edit_json, storage_bytes
):
    from novel2storyboard.pipeline.review import confirm_review2

    projects, store, *_ = review2_storage_case
    assert confirm_review2(store, "E01", source, config).ok
    dashboard = service(projects)
    assert dashboard.project(store.root.name).current["approved_episodes"].value == 1
    edit_json(
        store,
        "n5/E01",
        lambda d: d["episode"]["scenes"][0]["shots"][0].update(summary="外部已修改"),
    )
    before = storage_bytes(projects.root)
    assert dashboard.project(store.root.name).current["approved_episodes"].value == 0
    assert storage_bytes(projects.root) == before


def test_one_bad_episode_remains_partial(review2_storage_case, storage_bytes):
    projects, store, *_ = review2_storage_case
    store.path("n5/E02").write_bytes(b"{broken")
    before = storage_bytes(projects.root)
    report = service(projects).project(store.root.name)
    metric = report.current["needs_human"]
    assert metric.state == "partial" and metric.unknown_count is None
    assert report.current["generated_episodes"].value == 1
    assert storage_bytes(projects.root) == before


def test_busy_project_does_not_block_other_projects(review2_storage_case, storage_bytes):
    projects, store, *_ = review2_storage_case
    from novel2storyboard.server.models import AdaptationParameters

    preview = projects.preview("第一章 测试\n这是另一部隔离作品。")
    other = projects.create("另一部", preview.preview_id, AdaptationParameters())
    before = storage_bytes(projects.root)
    with projects.access.write(store.root.name):
        result = service(projects).all()
    assert {p.project_id: p.reason for p in result.projects} == {
        store.root.name: "busy",
        other.project_id: None,
    }
    assert result.aggregate.coverage.unavailable_projects == 1
    assert result.aggregate.current["planned_episodes"].state == "partial"
    assert storage_bytes(projects.root) == before


def test_removed_project_is_not_scanned(review2_storage_case, storage_bytes):
    projects, store, *_ = review2_storage_case
    index = projects.index.read()
    index.projects = []
    projects.index.save(index)
    before = storage_bytes(projects.root)
    result = service(projects).all()
    assert result.projects == ()
    assert storage_bytes(projects.root) == before and store.root.exists()


@pytest.mark.parametrize("unsafe", ["symlink", "hardlink", "fifo", "traversal"])
def test_unsafe_inputs_are_refused(review2_storage_case, tmp_path, storage_bytes, unsafe):
    projects, store, *_ = review2_storage_case
    import os

    if unsafe == "traversal":
        body = json.loads(projects.index.path.read_bytes())
        body["projects"][0]["run_dir"] = "../私密"
        projects.index.path.write_text(json.dumps(body))
    else:
        path = store.root / "calls" / "n5__E01.999.json"
        if unsafe == "symlink":
            path.symlink_to(tmp_path / "不存在的私密文件")
        elif unsafe == "hardlink":
            os.link(store.path("n5/E01"), path)
        else:
            os.mkfifo(path)
    result = service(projects).all()
    assert result.aggregate.state == "unavailable"
    assert not (projects.root / "observations").exists()


@pytest.mark.parametrize(
    "limit", ["MAX_FILE_BYTES", "MAX_TOTAL_BYTES", "MAX_ENTRIES", "MAX_PROJECTS"]
)
def test_project_limits_refuse_truncation(review2_storage_case, monkeypatch, storage_bytes, limit):
    from novel2storyboard.server import dashboard_capture

    projects, _, *_ = review2_storage_case
    before = storage_bytes(projects.root)
    monkeypatch.setattr(dashboard_capture, limit, 0 if limit == "MAX_PROJECTS" else 1)
    result = service(projects).all()
    assert result.aggregate.state == "unavailable"
    assert result.aggregate.reason == "too_large"
    assert storage_bytes(projects.root) == before


def test_pending_transaction_is_not_recovered(review2_storage_case, storage_bytes):
    projects, _, *_ = review2_storage_case
    (projects.root / ".change-isolated").mkdir()
    (projects.root / ".change-isolated" / "pending").write_text("隔离测试")
    before = storage_bytes(projects.root)
    result = service(projects).all()
    assert result.aggregate.state == "unavailable"
    assert result.aggregate.trend == {} and result.aggregate.trend_days == ()
    assert storage_bytes(projects.root) == before


@pytest.mark.parametrize("target", ["artifact", "events"])
def test_capture_detects_external_change(review2_storage_case, monkeypatch, target):
    from novel2storyboard.server import dashboard_capture

    projects, store, *_ = review2_storage_case
    method = "read_tree" if target == "artifact" else "_event_payload"
    original = getattr(dashboard_capture, method)
    count = 0

    def changed(*args, **kwargs):
        nonlocal count
        payload = original(*args, **kwargs)
        count += 1
        if count == 1:
            if target == "artifact":
                path = store.path("n5/E01")
                path.write_bytes(path.read_bytes() + b"\n")
            else:
                path = projects.root / "observations/v1/projects" / store.root.name / "events"
                path.mkdir(parents=True)
                (path / "changed.json").write_bytes(b"{}")
        return payload

    monkeypatch.setattr(dashboard_capture, method, changed)
    result = service(projects).project(store.root.name)
    assert result.reason == "changed" and result.state == "unavailable"


def test_observation_damage_is_partial_and_never_repaired(review2_storage_case, storage_bytes):
    projects, store, *_ = review2_storage_case
    events = projects.root / "observations/v1/projects" / store.root.name / "events"
    events.mkdir(parents=True)
    (events / (str(uuid4()) + ".json")).write_text('{"schemaVersion":99}')
    (events / ".pending-isolated").write_bytes(b"{")
    before = storage_bytes(projects.root)
    result = service(projects).project(store.root.name)
    assert result.recorded["responses"].state == "unknown"
    assert result.coverage.invalid_records == 2
    assert storage_bytes(projects.root) == before


def test_example_has_only_separate_current_metrics(review2_storage_case, storage_bytes):
    from export_helpers import EXAMPLE

    from novel2storyboard.server.examples import ExampleProject

    projects, _, *_ = review2_storage_case
    projects.example = ExampleProject(EXAMPLE)
    before = storage_bytes(projects.root)
    result = service(projects).all()
    assert result.example.project_id == EXAMPLE_ID
    assert result.example.current["generated_episodes"].value > 0
    assert result.example.historical["responses"].state == "unrecorded"
    assert result.aggregate.coverage.project_count == 1
    assert storage_bytes(projects.root) == before


@pytest.mark.parametrize("change", ["n4_stale", "n5_stale", "review1", "fallback", "placeholder"])
def test_current_approval_excludes_all_invalidations(
    review2_storage_case, source, config, edit_json, make_fallback, change
):
    from novel2storyboard.pipeline.review import confirm_review2

    projects, store, *_ = review2_storage_case
    assert confirm_review2(store, "E01", source, config).ok
    if change.endswith("stale"):
        store.mark_stale(change[:2] + "/E01", "作者尚未处理的过期原因")
    elif change == "review1":
        edit_json(store, "n3/plan_draft", lambda d: d["episodes"][0].update(title="作者改过"))
    else:
        make_fallback(store, edit_json, needs_human=change == "fallback")
    metrics = service(projects).project(store.root.name).current
    assert metrics["approved_episodes"].value == 0
    assert metrics["needs_human"].value == int(change == "fallback")


def test_missing_generated_is_unknown_not_ungenerated(review2_storage_case):
    projects, store, *_ = review2_storage_case
    store.path("n5/E02").unlink()
    metrics = service(projects).project(store.root.name).current
    assert metrics["generated_episodes"].value == 1
    assert metrics["unknown_episodes"].value == 1
    assert metrics["ungenerated_episodes"].value == 0


def test_example_capture_does_not_read_disk_or_index(review2_storage_case, monkeypatch):
    from pathlib import Path

    from export_helpers import EXAMPLE

    from novel2storyboard.server.examples import ExampleProject

    projects, *_ = review2_storage_case
    projects.example = ExampleProject(EXAMPLE)
    monkeypatch.setattr(Path, "read_bytes", lambda *a: pytest.fail("示例不得重读磁盘"))
    monkeypatch.setattr(projects.index, "read", lambda **kw: pytest.fail("示例不得读索引"))
    assert service(projects).project(EXAMPLE_ID).current["generated_episodes"].value == 3


def test_invalid_pristine_does_not_hide_readable_shots(review2_storage_case):
    projects, store, *_ = review2_storage_case
    store.path("n5/E02.pristine").write_bytes(b"{broken")
    metrics = service(projects).project(store.root.name).current
    assert metrics["generated_episodes"].value == 2
    assert metrics["needs_human"].state == "ok"
    assert metrics["approval_rate"].state == "partial"


@pytest.mark.parametrize("name", ["未知", "n5/未知", "未知目录", "n5/未知目录"])
def test_unknown_inputs_cannot_hide_links_or_directories(review2_storage_case, name):
    projects, store, *_ = review2_storage_case
    path = store.root / name
    if name.endswith("目录"):
        path.mkdir()
    else:
        path.symlink_to(store.path("source"))
    assert service(projects).project(store.root.name).state == "unavailable"


@pytest.mark.parametrize("key", ["review1/plan", "review1/bible", "review1/points"])
def test_bad_public_review_material_keeps_shots_but_not_approval(review2_storage_case, key):
    projects, store, *_ = review2_storage_case
    store.path(key).write_bytes(b"{broken")
    metrics = service(projects).project(store.root.name).current
    assert metrics["generated_episodes"].value == 2
    assert metrics["needs_human"].value == 0
    assert metrics["approved_episodes"].value is None
    assert metrics["approved_episodes"].known_count == 0


def test_project_removed_after_shelf_capture_reports_not_found(review2_storage_case, monkeypatch):
    from novel2storyboard.server import dashboard_capture

    projects, store, *_ = review2_storage_case
    original = dashboard_capture.capture

    def removed(*args):
        projects.remove(store.root.name)
        return original(*args)

    monkeypatch.setattr(dashboard_capture, "capture", removed)
    result = service(projects).all()
    assert [(item.state, item.reason) for item in result.projects] == [("unavailable", "not_found")]
    assert result.aggregate.coverage.unavailable_projects == 1


def test_oversized_observation_makes_report_unavailable_without_truncation(review2_storage_case):
    projects, store, *_ = review2_storage_case
    events = projects.root / "observations/v1/projects" / store.root.name / "events"
    events.mkdir(parents=True)
    (events / (str(uuid4()) + ".json")).write_bytes(b"x" * (64 * 1024 + 1))
    result = service(projects).all()
    assert result.projects[0].reason == result.aggregate.reason == "too_large"
    assert result.aggregate.state == "unavailable"


def test_all_damaged_episodes_are_unknown_not_zero(review2_storage_case, storage_bytes):
    projects, store, *_ = review2_storage_case
    for eid in ("E01", "E02"):
        store.path(f"n5/{eid}").write_bytes(b"{broken")
    before = storage_bytes(projects.root)
    report = service(projects).project(store.root.name)
    for key in (
        "generated_episodes",
        "ungenerated_episodes",
        "approved_episodes",
        "needs_human",
        "needs_human_rate",
        "approval_rate",
    ):
        assert report.current[key].value is None
        assert report.current[key].state == "unknown"
    assert report.current["unknown_episodes"].value == 2
    assert storage_bytes(projects.root) == before


def test_all_query_fixes_one_date_filter_basis(review2_storage_case, monkeypatch):
    from datetime import UTC, datetime, timedelta

    from novel2storyboard.server import dashboard_service
    from novel2storyboard.server.dashboard_models import CapturedProject
    from novel2storyboard.server.dashboard_stats import summarize

    projects, _, *_ = review2_storage_case
    chosen = []

    class Clock:
        ticks = 0

        @classmethod
        def now(cls, tz):
            value = datetime(2026, 11, 28, 15, 59, 59, tzinfo=UTC) + timedelta(seconds=cls.ticks)
            cls.ticks += 2
            return value

    monkeypatch.setattr(dashboard_service, "datetime", Clock)
    dashboard = service(projects)

    def project(pid, *, period, now):
        chosen.append(now)
        return summarize(CapturedProject(pid))

    monkeypatch.setattr(dashboard, "project", project)
    result = dashboard.all(period="last7Days")
    assert chosen and chosen[0] is not None
    assert all(value == chosen[0] for value in chosen)
    assert result.aggregate.captured_at is not None
