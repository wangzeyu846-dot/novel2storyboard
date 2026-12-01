"""桌面与命令行复用同一初始化及配置写入，不触发模型。"""

import os

import pytest

from novel2storyboard.pipeline.config import ConfigError, load_config
from novel2storyboard.pipeline.config_io import save_config
from novel2storyboard.pipeline.project import initialize_project
from novel2storyboard.pipeline.store import SETTINGS, SOURCE, ArtifactError, RunStore
from novel2storyboard.schema import ProjectSettings


def test_initialize_preserves_runstore_format_and_refuses_overwrite(tmp_path, source):
    store = RunStore(tmp_path / "作品")
    settings = ProjectSettings(aspect_ratio="16:9")
    initialize_project(store, source, settings)
    assert store.read(SOURCE, type(source)) == source
    assert store.read(SETTINGS, ProjectSettings) == settings
    assert store.keys() == [SETTINGS, SOURCE]
    before = store.path(SOURCE).read_bytes()
    with pytest.raises(ArtifactError, match="已经存在"):
        initialize_project(store, source, ProjectSettings())
    assert store.path(SOURCE).read_bytes() == before


def test_config_roundtrip_and_replace_failure_preserve_previous(tmp_path, config, monkeypatch):
    path = tmp_path / "n2s.toml"
    save_config(path, config)
    assert load_config(path) == config
    before = path.read_bytes()
    updated = config.model_copy(deep=True)
    updated.models["flash"].name = '测试"模型\\名称\n第二行'
    updated.max_cost_per_run = 2
    save_config(path, updated)
    assert load_config(path) == updated
    previous = path.read_bytes()

    def fail_replace(*args):
        raise OSError("模拟磁盘写入失败")

    monkeypatch.setattr(os, "replace", fail_replace)
    with pytest.raises(OSError):
        save_config(path, config)
    assert path.read_bytes() == previous and previous != before
    assert list(tmp_path.iterdir()) == [path]


@pytest.mark.parametrize("number", ["nan", "inf"])
def test_fractional_duration_support_still_rejects_nonfinite_config(tmp_path, config, number):
    path = tmp_path / "n2s.toml"
    save_config(path, config)
    path.write_text(
        path.read_text().replace("duration_sec = [60, 90]", f"duration_sec = [{number}, 90]")
    )
    with pytest.raises(ConfigError):
        load_config(path)
