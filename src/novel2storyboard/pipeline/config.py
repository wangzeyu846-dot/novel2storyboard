"""流水线配置：用哪些模型、各节点用哪个模型、重试次数、单集参数、费用上限。

换模型只改配置文件，不改代码（ADR-004、ADR-011）。密钥不写在配置里，配置只记录
“密钥放在哪个环境变量”。
"""

import json
import tomllib
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from novel2storyboard.schema.common import StrictModel
from novel2storyboard.schema.feedback import format_issues
from novel2storyboard.schema.parse import parse_json_as

MODEL_NODES = ("n1", "n2", "n3", "n4", "n5")
DurationTarget = Annotated[int | float, Field(allow_inf_nan=False)]


class ConfigError(Exception):
    """配置有问题。错误信息是给使用者看的中文。"""


class ModelSpec(StrictModel):
    name: str  # 发给接口的模型名
    base_url: str
    api_key_env: str  # 存放密钥的环境变量名
    input_price: float = Field(ge=0)  # 元 / 百万 tokens
    output_price: float = Field(ge=0)
    json_mode: bool = True  # 要求接口只返回 JSON（OpenAI 兼容接口的 response_format）
    # 深度思考模式。DeepSeek 新模型默认开启，输出量会多出几倍且温度参数失效，所以默认关闭
    # （ADR-012）。on：开启；off：关闭；omit：不发送这个参数，给不支持它的服务商用。
    thinking: Literal["on", "off", "omit"] = "off"
    # 思考开关的参数形式：DeepSeek 是 {"thinking": {"type": ...}}；千问（百炼）是
    # {"enable_thinking": bool}，而且 qwen4-max 默认开启思考，必须显式关掉
    thinking_param: Literal["thinking", "enable_thinking"] = "thinking"


class NodeSettings(StrictModel):
    model: str  # models 里的键
    temperature: float = Field(default=0.7, ge=0, le=2)
    max_output_tokens: int = Field(default=8000, ge=1)


class EpisodeTargets(StrictModel):
    """一集的目标参数。根据市面漫剧的公开规格推算，只用于提示，不做硬性限制。"""

    # 桌面合同允许小数秒；保留旧整数配置的表示，避免无意义的输入指纹变化。
    duration_sec: tuple[DurationTarget, DurationTarget] = (60, 90)
    shots: tuple[int, int] = (15, 25)
    dialogue_chars: tuple[int, int] = (150, 250)
    # 实测约 1000 字原文 ≈ 100 秒成片；要做约 1 分钟一集，每集原文要更短（ADR-017）
    source_chars: tuple[int, int] = (500, 800)
    max_line_chars: int = Field(default=30, ge=1)
    # 按原文估算成片秒数的系数：对白（引号里）每字约 0.2 秒，叙述每字约 0.11 秒。
    # 用两部作品 14 集分镜拟合，分集计划按它分集（ADR-025）；有了真实配音再校准
    seconds_per_quoted_char: float = Field(default=0.2, gt=0)
    seconds_per_other_char: float = Field(default=0.11, gt=0)


class PipelineConfig(StrictModel):
    models: dict[str, ModelSpec]
    nodes: dict[str, NodeSettings]
    max_repair_retries: int = Field(default=2, ge=0)
    max_network_retries: int = Field(default=3, ge=0)
    max_feedback_issues: int = Field(default=20, ge=1)
    max_cost_per_run: float = Field(default=10.0, gt=0)
    targets: EpisodeTargets = Field(default_factory=EpisodeTargets)

    @model_validator(mode="after")
    def _nodes_are_complete(self) -> Self:
        # 评测要用到 judge、baseline_* 等额外节点，所以只检查流水线必需的 n1～n5
        missing = sorted(set(MODEL_NODES) - set(self.nodes))
        if missing:
            raise ValueError(f"nodes 必须包含 {'、'.join(MODEL_NODES)}；缺少：{'、'.join(missing)}")
        for node, settings in self.nodes.items():
            if settings.model not in self.models:
                raise ValueError(f"节点 {node} 指定的模型“{settings.model}”不在 models 里")
        return self

    def model_for(self, node: str) -> ModelSpec:
        return self.models[self.nodes[node].model]


def load_config(path: Path) -> PipelineConfig:
    """读取 TOML 配置文件。"""
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigError(f"找不到配置文件：{path}") from None
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"配置文件格式不对（不是合法的 TOML）：{exc}") from None
    config, issues = parse_json_as(PipelineConfig, json.dumps(data))
    if config is None:
        raise ConfigError(f"配置文件 {path} 有问题：\n{format_issues(issues)}")
    return config
