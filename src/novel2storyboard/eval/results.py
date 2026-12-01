"""评测的结果行：一个样本（作品 × 产物 × 变体 × 第几次 × 评委）一行，追加写进 results.jsonl。

“哪些样本已经做过”也由结果行判断：重新运行同一个实验时，已完成的直接跳过，不重复花钱。
"""

from pathlib import Path
from typing import Literal

from pydantic import Field, ValidationError

from novel2storyboard.eval.metrics import CallStats
from novel2storyboard.schema.common import StrictModel

RESULTS_FILE = "results.jsonl"
FROZEN_REPEAT = 1  # 节点评测不重新生成，只有“第 1 次”；第二次评分用 variant 区分


class ResultRow(StrictModel):
    experiment: str
    novel: str
    key: str
    variant: str
    repeat: int
    judge_node: str
    status: Literal["ok", "refused", "degraded", "judge_failed"]
    reason: str | None
    metrics: dict[str, float]
    scores: dict[str, int]
    # 评委的分项理由和证据（指标 → 文字），人工校准表格逐条展示；默认空，旧结果文件仍能读
    judge_notes: dict[str, str] = Field(default_factory=dict)
    calls: CallStats | None  # 这次生成的调用统计；节点评测没有生成，为空
    # 产物用的 Prompt 版本：重跑样本取自调用记录，节点评测取自冻结目录的 prompt_versions.json
    prompt_version: int | None
    judge_cost: float
    # 评委用的评分卡版本：评分卡改版后重评，比较一致程度时要分得清；旧结果文件没有，为空
    rubric_version: int | None = None
    # 产出这个产物的那次生成（调用记录名）：对照组一次调用产出好几个产物，报告统计生成过程时
    # 按它去重；旧结果文件没有，为空（报告按产物键算）
    generation_unit: str | None = None


class ExperimentError(Exception):
    """实验没法继续，已完成的结果行都已保存。信息为中文。"""


# ---- 结果行的读写 ----


def read_rows(out: Path) -> list[ResultRow]:
    path = out / RESULTS_FILE
    if not path.is_file():
        return []
    rows = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            rows.append(ResultRow.model_validate_json(line))
        except ValidationError as exc:
            # 不能悄悄跳过：跳过的行会被当作“没做过”而重复花钱
            raise ExperimentError(f"结果文件 {path} 第 {number} 行格式不对，请先修好：{exc}")
    return rows


def append_row(out: Path, row: ResultRow) -> None:
    """每完成一行立刻追加：中途被打断时，已完成的结果不丢。"""
    out.mkdir(parents=True, exist_ok=True)
    with (out / RESULTS_FILE).open("a", encoding="utf-8") as file:
        file.write(row.model_dump_json() + "\n")


RowId = tuple[str, str, str, str, int, str]


def _done(out: Path) -> set[RowId]:
    # 任何状态都算完成：被拒绝的重跑原因是确定的，再试也一样，不该重复尝试
    return {
        (r.experiment, r.novel, r.key, r.variant, r.repeat, r.judge_node) for r in read_rows(out)
    }


def pending_judge(
    out: Path, novel: str, keys: list[str], *, variant: str, judge_node: str
) -> list[str]:
    """节点评测里还没完成的产物。命令行用它先报价，judge_frozen 用它跳过已完成的。"""
    done = _done(out)
    return [
        key
        for key in keys
        if (out.name, novel, key, variant, FROZEN_REPEAT, judge_node) not in done
    ]


def pending_rerun(
    out: Path, novel: str, keys: list[str], *, variant: str, repeat: int, judge_node: str
) -> list[tuple[str, int]]:
    """重跑样本里还没完成的（产物, 第几次）。"""
    done = _done(out)
    return [
        (key, index)
        for key in keys
        for index in range(1, repeat + 1)
        if (out.name, novel, key, variant, index, judge_node) not in done
    ]


def copy_rows(out: Path, novel: str, key: str, variant: str, repeat: int) -> list[ResultRow]:
    """同一份工作副本（产物、变体、第几次相同）已有的结果行，不论是哪个评委评的。

    “要不要重新生成”只看这个：换评委再评同一批样本时，必须评同一份产物，
    否则两个评委的分数没法配对比较，还会白花生成的钱。
    """
    return [
        r
        for r in read_rows(out)
        if (r.experiment, r.novel, r.key, r.variant, r.repeat)
        == (out.name, novel, key, variant, repeat)
    ]
