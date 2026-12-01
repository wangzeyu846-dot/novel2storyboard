"""大模型评委：按评分卡给一个产物的每个评委指标打 1～5 分（设计文档 8.1）。

一个样本只调用一次评委，一次给出这个节点全部指标的分数：逐个指标调用会让一轮评测的
调用次数翻两三倍，超出预算。评委的输出和生成节点一样可能不合格，所以复用同一套
“反馈 → 重试”循环；重试用尽时不降级，交给调用方记为“评委失败”，不计入平均分。
"""

import json
import re
from dataclasses import dataclass
from pathlib import Path

from pydantic import Field

from novel2storyboard.eval.materials import judge_materials
from novel2storyboard.pipeline.config import PipelineConfig
from novel2storyboard.pipeline.llm import LLMClient
from novel2storyboard.pipeline.nodes.n0_preprocess import Source
from novel2storyboard.pipeline.repair import (
    CheckResult,
    NodeSpec,
    RepairOutcome,
    load_prompt,
    render_input,
    run_with_repair,
)
from novel2storyboard.pipeline.store import RunStore
from novel2storyboard.schema.common import (
    NonEmptyStr,
    StrictModel,
    ValidationIssue,
    find_duplicates,
)
from novel2storyboard.schema.parse import parse_json_as, strip_code_fence

RUBRICS_DIR = Path(__file__).parent / "rubrics"
# 指标名只取二级标题冒号前的英文名；中文名只给人看，改了也不影响程序
_METRIC_HEADING = re.compile(r"^## ([a-z_]+)：", re.MULTILINE)


@dataclass(frozen=True)
class Rubric:
    node: str
    version: int
    metrics: list[str]
    text: str  # 不含版本号那一行的全文，原样放进评委的系统提示


def load_rubric(node: str) -> Rubric:
    """读取节点的评分卡。格式和 Prompt 一样：首行是版本号，方便评测结果记录用的是哪一版。"""
    try:
        version, text = load_prompt(node, RUBRICS_DIR)
    except ValueError:
        raise ValueError(f"评分卡 {node}.md 的首行必须是 <!-- version: N -->") from None
    metrics = _METRIC_HEADING.findall(text)
    if not metrics:
        raise ValueError(f"评分卡 {node}.md 里没有指标：每个指标要写成“## 指标名：中文名”")
    return Rubric(node=node, version=version, metrics=metrics, text=text)


class MetricScore(StrictModel):
    metric: str
    score: int = Field(ge=1, le=5)
    reason: NonEmptyStr
    evidence: list[NonEmptyStr]


class JudgeVerdict(StrictModel):
    scores: list[MetricScore]


def verdict_notes(verdict: JudgeVerdict) -> dict[str, str]:
    """每个指标的理由和证据拼成一段文字，写进结果行，作者校准时能看到评委凭什么给分。"""
    return {
        s.metric: f"{s.reason}；证据：" + "".join(f"「{e}」" for e in s.evidence)
        for s in verdict.scores
    }


def check_verdict(verdict: JudgeVerdict, rubric: Rubric) -> CheckResult:
    """指标必须和评分卡一一对应：少了没法算平均分，多了或重复说明评委没按评分卡评。"""
    result = CheckResult()
    given = [s.metric for s in verdict.scores]
    expected = "、".join(rubric.metrics)
    for metric in rubric.metrics:
        if metric not in given:
            message = f"缺少指标 {metric} 的分数。评分卡的指标是：{expected}，每个都要打分"
            result.issues.append(ValidationIssue("metric_missing", "scores", message))
    for metric in dict.fromkeys(given):
        if metric not in rubric.metrics:
            message = f"指标 {metric} 不在评分卡里，请删掉。评分卡的指标只有：{expected}"
            result.issues.append(ValidationIssue("metric_unknown", "scores", message))
    for metric in find_duplicates(given):
        message = f"指标 {metric} 出现了不止一次，每个指标只能打一次分"
        result.issues.append(ValidationIssue("metric_duplicate", "scores", message))
    # 扣分不给证据，作者校准时没法判断扣得对不对（用户决定，2026-11-18）；满分可以不给
    for s in verdict.scores:
        if s.score < 5 and not s.evidence:
            message = f"指标 {s.metric} 打了 {s.score} 分，扣分必须给出证据：在 evidence 里至少照抄一处能看出问题的原文或产物片段"
            result.issues.append(ValidationIssue("evidence_missing", "scores", message))
    return result


def parse_verdict(text: str) -> tuple[JudgeVerdict | None, list[ValidationIssue]]:
    """解析评委回复，兼容两种常见的少包一层：

    - 只给了评分列表 `[{"metric": ...}, ...]`，少了外层 `{"scores": ...}`；
    - 用方括号把整个对象包了一层 `[{"scores": [...]}]`。
    内容都齐全，只是外形不对；交叉评委（千问）三次都这样回，反馈重试也改不过来（devlog #50）。
    格式上的小毛病由程序兜底，不让它白白耗掉重试次数。其余情况照常按格式检查。
    """
    try:
        data = json.loads(strip_code_fence(text))
    except (ValueError, RecursionError):
        return parse_json_as(JudgeVerdict, text)  # 交给通用解析，给出原有的中文报错
    if isinstance(data, list) and data and all(isinstance(item, dict) for item in data):
        if all("metric" in item for item in data):
            data = {"scores": data}
        elif len(data) == 1 and "scores" in data[0]:
            data = data[0]
    return parse_json_as(JudgeVerdict, json.dumps(data, ensure_ascii=False))


def run_judge(
    store: RunStore,
    source: Source,
    key: str,
    llm: LLMClient,
    config: PipelineConfig,
    node: str = "judge",
) -> tuple[JudgeVerdict | None, RepairOutcome[JudgeVerdict]]:
    """评一个产物。node 是配置里的节点名：主评委用 judge，交叉评委用 judge_cross。

    重试用尽时返回 (None, outcome)，outcome.exhausted 为真。
    """
    rubric = load_rubric(key.split("/", 1)[0])
    _, instructions = load_prompt("judge")
    spec = NodeSpec(name=node, draft_model=JudgeVerdict, check=check_verdict, parse=parse_verdict)
    system_prompt = f"{instructions}\n\n{rubric.text}"
    user_prompt = render_input(judge_materials(store, source, key))
    outcome = run_with_repair(spec, rubric, system_prompt, user_prompt, llm, config)
    return outcome.draft, outcome
