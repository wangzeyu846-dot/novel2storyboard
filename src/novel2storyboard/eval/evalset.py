"""评测集：把跑完的运行目录冻结成固定快照，评测时只复制副本来重跑。

目录结构：
    evalsets/<作品名>/run/                冻结的运行目录（不含 calls/）
    evalsets/<作品名>/run/prompt_versions.json  每个产物最近一次生成用的 Prompt 版本
    evalsets/<作品名>/run/generation_stats.json 每个产物最近一次生成的统计摘要（不含对话）
    evalsets/<作品名>/samples.toml        样本清单：[[samples]] key = "n4/E02" tags = [...]
"""

import json
import shutil
import tomllib
from pathlib import Path

from pydantic import ValidationError

from novel2storyboard.eval.calls import CALLS_DIR, latest_generation, read_call_records
from novel2storyboard.eval.genstats import GENERATION_STATS_FILE, collect_generation_stats
from novel2storyboard.pipeline.store import RunStore
from novel2storyboard.schema.common import StrictModel

VERSIONS_FILE = "prompt_versions.json"


class EvalsetError(Exception):
    """评测集的文件缺失或格式不对。信息为中文。"""


class Sample(StrictModel):
    key: str
    tags: list[str]


def freeze_run(src: Path, dest: Path) -> None:
    """复制运行目录作为冻结快照，不覆盖已有目录。

    不复制 calls/：调用记录含完整对话，体积大且会随之后的实验增长；
    但各产物当时用的 Prompt 版本要留下，所以另存为 prompt_versions.json；生成统计
    （一次通过、重试、tokens、耗时、真实补齐的镜头数）另存为不含对话的 generation_stats.json。
    """
    if not (src / "state.json").is_file():
        raise EvalsetError(f"{src} 不是运行目录（找不到 state.json）")
    if dest.exists():
        raise EvalsetError(f"冻结目录 {dest} 已经存在，为避免覆盖已冻结的评测集，已停止")
    # 先解析调用记录再复制：记录损坏时直接停下，不留下缺了版本文件的半成品目录
    try:
        versions = _latest_prompt_versions(src / CALLS_DIR)
        stats = collect_generation_stats(RunStore(src))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise EvalsetError(
            f"{src / CALLS_DIR} 里有损坏的调用记录，无法确定 Prompt 版本：{exc}"
        ) from exc
    shutil.copytree(src, dest, ignore=shutil.ignore_patterns(CALLS_DIR))
    text = json.dumps(versions, ensure_ascii=False, indent=2, sort_keys=True)
    (dest / VERSIONS_FILE).write_text(text, encoding="utf-8")
    summary = {key: found.model_dump(mode="json") for key, found in stats.items()}
    text = json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True)
    (dest / GENERATION_STATS_FILE).write_text(text, encoding="utf-8")


def _latest_prompt_versions(calls: Path) -> dict[str, int | None]:
    """每个产物最近一次生成的 Prompt 版本。

    取这次生成里最后一条 call，因为它是最终被采用的那次调用。
    """
    versions: dict[str, int | None] = {}
    for key, records in sorted(read_call_records(calls).items()):
        chosen, _ = latest_generation(records)
        versions[key] = chosen[-1].get("prompt_version") if chosen else None
    return versions


def load_samples(evalset: Path) -> list[Sample]:
    path = evalset / "samples.toml"
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        return [Sample.model_validate(item) for item in data.get("samples", [])]
    except OSError as exc:
        raise EvalsetError(f"读不了样本清单 {path}：{exc}") from exc
    except (tomllib.TOMLDecodeError, ValidationError) as exc:
        raise EvalsetError(f"样本清单 {path} 的格式不对：{exc}") from exc


def set_aside(dest: Path) -> None:
    """把上次被打断留下的工作目录挪到旁边（改名为 <名字>.interruptedN），dest 不存在时什么也不做。

    不能删：里面的调用记录是真花了的钱，累计花费要算上它；也不能接着用：半截的调用记录
    会混进这次生成的统计。
    """
    if not dest.exists():
        return
    number = 1
    while (aside := dest.with_name(f"{dest.name}.interrupted{number}")).exists():
        number += 1
    dest.rename(aside)


def clone_for_sample(evalset: Path, dest: Path) -> RunStore:
    """把冻结的运行目录复制到 dest 当工作副本；实验只改副本，冻结目录始终不变。"""
    frozen = evalset / "run"
    if not frozen.is_dir():
        raise EvalsetError(f"评测集 {evalset} 里没有冻结的运行目录 run/")
    if dest.exists():
        raise EvalsetError(f"工作目录 {dest} 已经存在，请换一个目录")
    shutil.copytree(frozen, dest)
    return RunStore(dest)
