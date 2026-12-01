"""固定配置结构的 TOML 写出；回读校验成功后才替换原文件。"""

import json
import os
import tempfile
import tomllib
from pathlib import Path

from novel2storyboard.pipeline.config import ConfigError, PipelineConfig


def atomic_write(path: Path, data: bytes) -> None:
    """唯一临时文件避免并发覆盖；写入失败不留下半份配置。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".write-", delete=False) as file:
            temporary = Path(file.name)
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def config_bytes(config: PipelineConfig) -> bytes:
    """只序列化已定义字段；模型配置只有密钥环境变量名，没有密钥值。"""
    checked = PipelineConfig.model_validate(config.model_dump())
    data = checked.model_dump(mode="json")

    def literal(value: object) -> str:
        return json.dumps(value, ensure_ascii=False, allow_nan=False)

    lines = ["# 镜书执行配置，不含密钥。"]
    for key, value in data.items():
        if key not in ("models", "nodes", "targets"):
            lines.append(f"{key} = {literal(value)}")
    for section in ("models", "nodes"):
        for name, fields in data[section].items():
            lines.append(f"\n[{section}.{literal(name)}]")
            lines.extend(f"{key} = {literal(value)}" for key, value in fields.items())
    lines.append("\n[targets]")
    lines.extend(f"{key} = {literal(value)}" for key, value in data["targets"].items())
    text = "\n".join(lines) + "\n"
    if PipelineConfig.model_validate(tomllib.loads(text)) != checked:
        raise ConfigError("配置写出后回读结果不一致，原配置未修改。")
    return text.encode("utf-8")


def save_config(path: Path, config: PipelineConfig) -> None:
    atomic_write(path, config_bytes(config))
