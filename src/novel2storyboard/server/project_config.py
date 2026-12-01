"""将桌面参数映射到既有配置；风格说明只保存在桌面元数据中。"""

import copy
import json
from pathlib import Path
from typing import Literal

from novel2storyboard.pipeline.config import PipelineConfig, load_config
from novel2storyboard.pipeline.config_io import config_bytes, save_config
from novel2storyboard.pipeline.nodes.n0_preprocess import Source
from novel2storyboard.pipeline.staleness import refresh_staleness
from novel2storyboard.pipeline.store import SETTINGS, SOURCE, RunStore, UnitState
from novel2storyboard.schema import ProjectSettings
from novel2storyboard.schema.common import StrictModel
from novel2storyboard.server.models import AdaptationParameters
from novel2storyboard.server.storage import checked_path


class ProjectMetadata(StrictModel):
    format_version: Literal[1] = 1
    project_id: str
    name: str
    style_note: str


def merge_parameters(config: PipelineConfig, parameters: AdaptationParameters) -> PipelineConfig:
    values = config.model_dump()
    # 整数秒保持旧表示，小数秒原样保留；不截断、不绕过核心校验。
    values["targets"]["duration_sec"] = [
        int(value) if value == int(value) else value for value in parameters.duration_sec
    ]
    values["targets"]["shots"] = parameters.shots
    values["max_cost_per_run"] = parameters.max_cost_per_run
    return PipelineConfig.model_validate(values)


def initialize_defaults(root: Path, public_config: Path) -> PipelineConfig:
    path = checked_path(root, "n2s.toml")
    if not path.exists():
        # 只能读取启动方指定的公开资源，不查找当前目录的 n2s.toml 或 .env。
        save_config(path, load_config(public_config))
    return load_config(path)


def read_parameters(directory: Path) -> AdaptationParameters:
    config = load_config(directory / "n2s.toml")
    settings = RunStore(directory).read(SETTINGS, ProjectSettings)
    metadata = ProjectMetadata.model_validate_json((directory / "project.json").read_bytes())
    return AdaptationParameters(
        duration_sec=config.targets.duration_sec,
        shots=config.targets.shots,
        max_cost_per_run=config.max_cost_per_run,
        aspect_ratio=settings.aspect_ratio,
        style_note=metadata.style_note,
    )


class _StatePreview(RunStore):
    """在内存暂存核心过期检查的状态写入，验证完成后和配置一起发布。"""

    def __init__(self, directory: Path):
        super().__init__(directory)
        self.states = super()._load_states()

    def _load_states(self) -> dict[str, UnitState]:
        return copy.deepcopy(self.states)

    def _save_states(self, states: dict[str, UnitState]) -> None:
        self.states = copy.deepcopy(states)


def parameter_changes(directory: Path, parameters: AdaptationParameters) -> dict[Path, bytes]:
    # 对服务内部调用也重新验证，防止 model_copy(update=...) 绕过校验后写坏文件。
    parameters = AdaptationParameters.model_validate(parameters.model_dump())
    config = merge_parameters(load_config(directory / "n2s.toml"), parameters)
    store = _StatePreview(directory)
    settings = store.read(SETTINGS, ProjectSettings)
    settings.aspect_ratio = parameters.aspect_ratio
    metadata = ProjectMetadata.model_validate_json((directory / "project.json").read_bytes())
    metadata.style_note = parameters.style_note
    refresh_staleness(store, store.read(SOURCE, Source), config)
    # settings 作为作者改动保存，审核点 1 的原有指纹规则会要求重新确认。
    return {
        directory / "n2s.toml": config_bytes(config),
        directory / "settings.json": settings.model_dump_json(indent=2).encode("utf-8"),
        directory / "project.json": metadata.model_dump_json(indent=2).encode("utf-8"),
        directory / "state.json": json.dumps(
            {key: state.model_dump(mode="json") for key, state in sorted(store.states.items())},
            ensure_ascii=False,
            indent=2,
        ).encode("utf-8"),
    }
