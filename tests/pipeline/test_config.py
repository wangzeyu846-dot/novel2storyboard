from pathlib import Path

import pytest

from novel2storyboard.pipeline.config import ConfigError, EpisodeTargets, load_config

ROOT = Path(__file__).parents[2]
EXAMPLE = ROOT / "n2s.example.toml"


def write(tmp_path: Path, transform) -> Path:
    path = tmp_path / "n2s.toml"
    path.write_text(transform(EXAMPLE.read_text(encoding="utf-8")), encoding="utf-8")
    return path


def test_example_config_loads():
    config = load_config(EXAMPLE)
    n1_model = config.models[config.nodes["n1"].model]
    assert (n1_model.name, n1_model.input_price, n1_model.output_price) == (
        "deepseek-v4-pro",
        9,
        27,
    )
    assert config.models[config.nodes["n5"].model].name == "deepseek-flash"
    assert {"n1", "n2", "n3", "n4", "n5"} <= set(config.nodes)  # 评测用的额外节点允许存在


def test_defaults_match_decisions():
    config = load_config(EXAMPLE)
    assert config.max_repair_retries == 2
    assert config.max_network_retries == 3
    assert config.max_feedback_issues == 20
    assert config.max_cost_per_run == 10.0
    assert config.targets.max_line_chars == 30
    assert config.targets.shots == (15, 25)  # ADR-013：每镜约 3 秒，60～90 秒常超过 20 镜
    # ADR-017：实测约 1000 字原文 ≈ 100 秒成片，要做约 1 分钟一集，每集原文要更短
    assert config.targets.source_chars == (500, 800)
    assert EpisodeTargets().source_chars == (500, 800)
    # 估算系数用两部作品 14 集分镜拟合（ADR-025）
    assert EpisodeTargets().seconds_per_quoted_char == 0.2
    assert EpisodeTargets().seconds_per_other_char == 0.11


def test_config_rejects_missing_node(tmp_path):
    path = write(tmp_path, lambda s: s.replace("[nodes.n5]", "[nodes.n9]"))
    with pytest.raises(ConfigError, match="缺少：n5"):
        load_config(path)


def test_config_rejects_node_pointing_to_unknown_model(tmp_path):
    path = write(
        tmp_path, lambda s: s.replace('[nodes.n1]\nmodel = "pro"', '[nodes.n1]\nmodel = "没有这个"')
    )
    with pytest.raises(ConfigError, match="没有这个"):
        load_config(path)


def test_missing_file_and_bad_toml_give_chinese_errors(tmp_path):
    with pytest.raises(ConfigError, match="找不到"):
        load_config(tmp_path / "nope.toml")
    bad = tmp_path / "bad.toml"
    bad.write_text("这不是 = = toml", encoding="utf-8")
    with pytest.raises(ConfigError, match="格式"):
        load_config(bad)


def test_example_config_turns_thinking_off_for_every_model():
    config = load_config(EXAMPLE)
    assert {spec.thinking for spec in config.models.values()} == {"off"}


def test_thinking_rejects_unknown_value(tmp_path):
    path = write(tmp_path, lambda s: s.replace('thinking = "off"', 'thinking = "maybe"', 1))
    with pytest.raises(ConfigError, match="thinking"):
        load_config(path)


def test_thinking_defaults_to_off_when_not_written(tmp_path):
    def drop_thinking(text: str) -> str:
        return "\n".join(line for line in text.splitlines() if not line.startswith("thinking"))

    config = load_config(write(tmp_path, drop_thinking))
    assert {spec.thinking for spec in config.models.values()} == {"off"}


def test_storyboard_node_has_room_for_long_episodes():
    # 《阿Q正传》第 5、9 集的分镜超过 8000 tokens 被截断，第 5 集因此降级（devlog #26、ADR-016）
    config = load_config(EXAMPLE)
    assert config.nodes["n5"].max_output_tokens == 16000
    assert config.nodes["n4"].max_output_tokens == 8000


def test_extra_nodes_are_allowed_but_core_nodes_required(tmp_path):
    config = load_config(EXAMPLE)
    assert config.nodes["judge"].model == "pro"
    assert config.nodes["judge_cross"].model == "qwen"
    assert config.models["qwen"].thinking_param == "enable_thinking"
    path = write(tmp_path, lambda s: s.replace("[nodes.n5]", "[nodes.n9]"))
    with pytest.raises(ConfigError, match="缺少：n5"):
        load_config(path)
