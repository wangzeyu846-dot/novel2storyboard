"""配置隔离、改参失败回滚、同作品占用和沿用核心过期判断。"""

import os
from pathlib import Path

import pytest

from novel2storyboard.pipeline.config import load_config
from novel2storyboard.pipeline.gates import review1_is_current
from novel2storyboard.pipeline.llm import FakeLLM
from novel2storyboard.pipeline.review import confirm_review1
from novel2storyboard.pipeline.runner import run
from novel2storyboard.pipeline.store import SETTINGS, SOURCE, RunStore
from novel2storyboard.schema import ProjectSettings
from novel2storyboard.server.errors import ServiceError
from novel2storyboard.server.models import AdaptationParameters
from novel2storyboard.server.projects import ProjectService

ROOT = Path(__file__).parents[2]


@pytest.fixture
def saved(tmp_path, source):
    service = ProjectService(tmp_path / "应用", ROOT / "n2s.example.toml")
    text = (ROOT / "tests/fixtures/pipeline/novel_3ch.txt").read_text()
    preview = service.preview(text)
    first = service.create("第一部", preview.preview_id, AdaptationParameters())
    second = service.create("第二部", preview.preview_id, AdaptationParameters())
    return service, first.project_id, second.project_id


def test_saved_config_is_complete_and_project_parameters_are_isolated(saved, config):
    service, first, second = saved
    changed = AdaptationParameters(
        duration_sec=(30, 60),
        shots=(8, 16),
        aspect_ratio="16:9",
        max_cost_per_run=2,
        style_note="水墨，暂不发给模型。",
    )
    assert service.update_parameters(first, changed) == changed
    assert service.parameters(first) == changed
    assert service.parameters(second) == AdaptationParameters()
    root = service.root / "projects" / first
    stored = load_config(root / "n2s.toml")
    assert stored.targets.duration_sec == (30, 60) and stored.targets.shots == (8, 16)
    assert stored.max_cost_per_run == 2 and stored.models == config.models
    assert stored.nodes == config.nodes and stored.max_repair_retries == config.max_repair_retries
    assert RunStore(root).read(SETTINGS, ProjectSettings).aspect_ratio == "16:9"
    assert "水墨" not in (root / "n2s.toml").read_text()
    assert "水墨" in (root / "project.json").read_text()
    assert service.defaults() == AdaptationParameters()


def test_busy_writes_refused_and_reads_use_complete_snapshot(saved):
    service, first, _ = saved
    previous = service.parameters(first)
    with service.access.write(first):
        for operation in (
            lambda: service.remove(first),
            lambda: service.update_parameters(
                first,
                AdaptationParameters(max_cost_per_run=3),
            ),
        ):
            with pytest.raises(ServiceError) as error:
                operation()
            assert error.value.status_code == 409 and error.value.issues[0].code == "project_busy"
        assert service.parameters(first) == previous
        assert service.list()[0].project_id
    assert service.update_parameters(first, AdaptationParameters(max_cost_per_run=3))


def test_failed_parameter_publish_keeps_all_previous_files(saved, monkeypatch):
    service, first, _ = saved
    before = {p: p.read_bytes() for p in service.root.rglob("*") if p.is_file()}
    replace = os.replace
    failed = False

    def fail_once(source, target):
        nonlocal failed
        if Path(target).name == "project.json" and not failed:
            failed = True
            raise OSError("模拟后续文件发布失败")
        replace(source, target)

    monkeypatch.setattr(os, "replace", fail_once)
    with pytest.raises(OSError):
        service.update_parameters(
            first, AdaptationParameters(max_cost_per_run=3, style_note="新风格")
        )
    assert failed
    assert {p: p.read_bytes() for p in service.root.rglob("*") if p.is_file()} == before
    assert service.parameters(first) == AdaptationParameters()


def test_parameter_changes_refresh_core_staleness_without_changing_outputs(saved, full_replies):
    service, first, _ = saved
    store = RunStore(service.root / "projects" / first)
    config = load_config(store.root / "n2s.toml")
    from novel2storyboard.pipeline.nodes.n0_preprocess import Source

    source = store.read(SOURCE, Source)
    llm = FakeLLM(full_replies())
    assert run(store, llm, config, approve_cost=lambda _: True).stopped_at == "review1"
    assert confirm_review1(store, source, config).ok
    assert run(store, llm, config, approve_cost=lambda _: True).stopped_at == "review2"
    output = store.path("n5/E01").read_bytes()
    calls = len(llm.calls)
    service.update_parameters(first, AdaptationParameters(shots=(4, 8)))
    assert store.state("n5/E01").stale_reason
    assert store.path("n5/E01").read_bytes() == output and len(llm.calls) == calls


def test_readonly_example_writes_are_refused(saved):
    service, _, _ = saved
    for operation in (
        lambda: service.remove("example-webnovel"),
        lambda: service.update_parameters(
            "example-webnovel",
            AdaptationParameters(),
        ),
    ):
        with pytest.raises(ServiceError) as error:
            operation()
        assert error.value.status_code == 403 and error.value.issues[0].code == "read_only_example"


@pytest.mark.parametrize(
    "changes,stale4,stale5,current",
    [
        ({}, False, False, True),
        ({"style_note": "仅保存风格", "max_cost_per_run": 3}, False, False, True),
        ({"shots": (5, 9)}, False, True, True),
        ({"duration_sec": (60.5, 90.5)}, True, True, True),
        ({"aspect_ratio": "16:9"}, False, False, False),
    ],
)
def test_parameter_effects_follow_existing_core_rules(
    saved, full_replies, changes, stale4, stale5, current
):
    service, first, _ = saved
    store = RunStore(service.root / "projects" / first)
    from novel2storyboard.pipeline.nodes.n0_preprocess import Source

    source = store.read(SOURCE, Source)
    config = load_config(store.root / "n2s.toml")
    # 保留作者已有的单镜头上限，更新画幅时不能被默认 8 秒覆盖。
    settings = store.read(SETTINGS, ProjectSettings)
    settings.max_shot_duration_sec = 10
    store.write_as_author(SETTINGS, settings)
    llm = FakeLLM(full_replies())
    assert run(store, llm, config, approve_cost=lambda _: True).stopped_at == "review1"
    assert confirm_review1(store, source, config).ok
    assert run(store, llm, config, approve_cost=lambda _: True).stopped_at == "review2"
    before_bible = store.path("review1/bible").read_bytes()
    parameters = AdaptationParameters(**changes)
    service.update_parameters(first, parameters)
    assert bool(store.state("n4/E01").stale_reason) == stale4
    assert bool(store.state("n5/E01").stale_reason) == stale5
    assert review1_is_current(store) == current
    assert store.read(SETTINGS, ProjectSettings).max_shot_duration_sec == 10
    assert store.path("review1/bible").read_bytes() == before_bible
    loaded = load_config(store.root / "n2s.toml")
    assert loaded.targets.duration_sec == parameters.duration_sec
    if not changes:
        assert type(loaded.targets.duration_sec[0]) is int
