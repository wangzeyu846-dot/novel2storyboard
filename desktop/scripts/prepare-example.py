"""从已有原创网文运行整理随包只读示例，无需密钥或模型调用。"""

import argparse
import hashlib
import json
import tempfile
from pathlib import Path

from example_checks import (
    SourceRun,
    sanitized_artifact,
    sanitized_state,
    validated_episode,
    validated_stage2,
)
from pydantic import BaseModel

from novel2storyboard.pipeline.config import MODEL_NODES, PipelineConfig, load_config
from novel2storyboard.pipeline.config_io import config_bytes
from novel2storyboard.pipeline.nodes.n0_preprocess import Source
from novel2storyboard.pipeline.store import SOURCE, ArtifactError, RunStore, board_key, fingerprint
from novel2storyboard.pipeline.units import n4_fingerprint, n5_fingerprint
from novel2storyboard.schema import SCHEMA_VERSION
from novel2storyboard.server.examples import (
    MANIFEST,
    PUBLIC_CONFIG,
    ExampleManifest,
    ExampleProject,
    artifact_keys,
)

ROOT = Path(__file__).resolve().parents[2]
FROZEN = ROOT / "evalsets/webnovel/run"
DEFAULT_OUTPUT = ROOT / "desktop/packaging/examples/webnovel"
SOURCES = ("webnovel_dur", "webnovel")


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _public_config() -> PipelineConfig:
    config = load_config(ROOT / "n2s.example.toml")
    nodes = {key: config.nodes[key] for key in MODEL_NODES}
    models = {key: config.models[key] for key in sorted({node.model for node in nodes.values()})}
    return config.model_copy(update={"nodes": nodes, "models": models})


def _prompt_versions(name: str, originals: dict[str, bytes], included: list[str]) -> dict[str, str]:
    frozen_versions = json.loads((FROZEN / "prompt_versions.json").read_bytes())
    versions = {
        key: f"第 {version} 版，产物与冻结评测集逐字节相同"
        for key, version in frozen_versions.items()
        if key in originals and originals[key] == (FROZEN / f"{key}.json").read_bytes()
    }
    if name == "webnovel_dur":
        versions.setdefault("n3/plan_draft", "第 6 版，见开发日志 #63")
        for eid in ("E01", "E03"):
            if eid in included:
                versions.setdefault(
                    f"n4/{eid}", "第 6 版的验证草稿，最终文字有调整，见开发日志 #64"
                )
    for key in frozen_versions:
        if key in originals:
            versions.setdefault(key, "历史快照未附可核对的 Prompt 版本")
    return versions


def _manifest(
    name: str,
    source: Source,
    store: RunStore,
    originals: dict[str, bytes],
    files: dict[str, bytes],
    episodes: list[str],
    included: list[str],
) -> ExampleManifest:
    command = f"uv run --no-sync python desktop/scripts/prepare-example.py --source {name}"
    degraded = [eid for eid in included if store.state(board_key(eid)).degraded]
    return ExampleManifest(
        name="原创网文示例",
        updated_at=f"2026-11-{'20' if name == 'webnovel_dur' else '19'}T00:00:00+08:00",
        source_run=name,
        source_sha256=_digest(originals[SOURCE]),
        source_artifacts_sha256=fingerprint(
            {key: _digest(data) for key, data in originals.items()}
        ),
        artifact_versions={
            "source": source.format_version,
            "pipeline": "0.1",
            "story_bible_and_episode": SCHEMA_VERSION,
        },
        prompt_versions=_prompt_versions(name, originals, included),
        included_episodes=included,
        omitted_episodes=episodes[len(included) :],
        degraded_episodes=degraded,
        limitations=[
            "小说为项目原创评测素材，人物、机构、地点和情节均为虚构。",
            "完整收录原文和分集计划，仅随包提供前几集的审核点 2 内容。其余剧集为示例未收录。",
            "剧集保留来源中的审核状态。需要人工处理的降级镜头保持标记。",
            "旧分镜未提供剧本行编号时，只能根据原文段落近似追溯。",
            "诊断保留必要的公开提示，历史调用记录和费用未随示例提供。",
            "随包配置来自公开样例，历史 Prompt 版本以可核对的记录为准。",
        ],
        prepare_command=command,
        files={path: _digest(data) for path, data in sorted(files.items())},
    )


def _prepare(name: str, runs_dir: Path) -> dict[str, bytes]:
    store = SourceRun(runs_dir / name)
    source = store.read(SOURCE, Source)
    if source != RunStore(FROZEN).read(SOURCE, Source):
        raise ValueError("源运行的小说原文与公开原创评测素材不一致。")
    config = _public_config()
    stage2 = validated_stage2(store, source, config)
    all_episodes = stage2.episode_ids()
    included: list[str] = []
    models: dict[str, BaseModel] = {}
    for eid in all_episodes[:3]:
        try:
            script, boards = validated_episode(store, stage2, source, config, eid)
            script_key = f"n4/{eid}"
            if store.state(script_key).input_fingerprint != n4_fingerprint(
                stage2, source, config, eid
            ) or store.state(board_key(eid)).input_fingerprint != n5_fingerprint(
                stage2, source, config, script
            ):
                raise ValueError(f"{eid} 的历史输入指纹与公开参数、设定和剧本不符。")
        except (ArtifactError, OSError, ValueError) as error:
            if not included:
                raise ValueError(f"{eid} 无法提供有效的剧本、分镜与原始分镜。") from error
            break
        included.append(eid)
        models.update({script_key: script, **boards})
    if not included:
        raise ValueError("正式分集计划没有可收录的剧集。")

    originals = {key: store.read_bytes(f"{key}.json") for key in artifact_keys(source, included)}
    files = {PUBLIC_CONFIG: config_bytes(config)}
    states = {}
    for key, original in originals.items():
        packaged = sanitized_artifact(original, models.get(key))
        states[key] = sanitized_state(store.state(key), original, packaged).model_dump(mode="json")
        files[f"{key}.json"] = packaged
    files["state.json"] = json.dumps(states, ensure_ascii=False, indent=2, sort_keys=True).encode()
    manifest = _manifest(name, source, store, originals, files, all_episodes, included)
    files[MANIFEST] = (manifest.model_dump_json(indent=2) + "\n").encode()
    return files


def _write(output: Path, files: dict[str, bytes], check: bool) -> None:
    if check:
        ExampleProject(output)
        if any((output / path).read_bytes() != data for path, data in files.items()):
            raise ValueError("整理后的示例与已有资源内容不同。")
        return
    if output.exists() or output.is_symlink():
        raise ValueError("输出目录已经存在。请为整理产物指定新目录，或使用 --check 检查现有资源。")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".example-") as temporary:
        staging = Path(temporary) / "webnovel"
        for path, data in files.items():
            staged = staging / path
            staged.parent.mkdir(parents=True, exist_ok=True)
            staged.write_bytes(data)
        ExampleProject(staging)
        staging.rename(output)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs-dir", type=Path, default=ROOT / "runs", help="旧运行目录的上级目录")
    parser.add_argument("--source", choices=("auto", *SOURCES), default="auto", help="来源快照")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="随包示例资源目录")
    parser.add_argument("--check", action="store_true", help="核对已有资源的可复现性")
    args = parser.parse_args()
    sources = SOURCES if args.source == "auto" else (args.source,)
    for name in sources:
        try:
            files = _prepare(name, args.runs_dir)
        except (ArtifactError, OSError, ValueError) as error:
            detail = str(error) if type(error) is ValueError else "必要文件无法读取或格式不兼容。"
            print(f"已有快照 {name} 未通过整理校验。{detail}")
            continue
        try:
            _write(args.output, files, args.check)
        except (ArtifactError, OSError, ValueError) as error:
            parser.error(str(error) if type(error) is ValueError else "无法验证或写入示例资源。")
        print(
            f"示例资源{'核对' if args.check else '整理'}完成，来源 {name}，共 {len(files)} 个文件。"
        )
        return
    parser.exit(1, "找不到可用的已有原始快照，请核对审核点 1 和分镜产物。\n")


if __name__ == "__main__":
    main()
