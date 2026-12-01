"""所有模型节点共用的“反馈 → 重试 → 降级”循环（设计文档 7.2）。

国内模型的 JSON 输出不保证符合格式，所以每次输出都要解析、检查；不合格就把上一次的
输出和问题列表发回去让模型修改。重试用尽后由调用方执行降级，流程不中断。
"""

import json
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from novel2storyboard.observations.generation import (
    checked_content,
    observe_content,
    program_repaired,
    prompt_loaded,
    repair_completed,
)
from novel2storyboard.pipeline.config import PipelineConfig
from novel2storyboard.pipeline.llm import LLMClient, LLMResponse
from novel2storyboard.schema.common import ValidationIssue
from novel2storyboard.schema.feedback import format_issues
from novel2storyboard.schema.parse import parse_json_as

PROMPTS_DIR = Path(__file__).parent.parent / "prompts"
_VERSION_LINE = re.compile(r"<!--\s*version:\s*(\d+)\s*-->")
_TRUNCATED = "输出太长，超过了最大输出长度，被截断了。请精简文字，确保输出一个完整的 JSON"
_RETRY_INSTRUCTION = "你上一次的输出有以下问题，请只修改有问题的地方，然后重新输出完整的 JSON："
# 模型偶尔把上一次的内容原样交回：两次收到的问题清单一样，它会以为自己已经改过了（devlog #45）
_UNCHANGED = "注意：你这次交回的内容和上一次一字未改，下面的问题一个都没有解决，请逐条修改。"
# 第 2 次重试接着对话改时，24 次里有 10 次把上一次原样交回（devlog #60），所以最后一次重试
# 不给模型看上一次的输出，只附上出过的问题，让它从头生成（ADR-022）
_FRESH_INSTRUCTION = (
    "补充说明：之前几次生成都没有通过检查，出现过下面这些问题（位置编号指的是之前的输出，"
    "仅供参考）。请从头重新生成，注意避免这些问题，然后输出完整的 JSON："
)


@dataclass
class CheckResult:
    """检查结果。问题会触发重试；提示只存下来给作者看（设计文档 7.3）。"""

    issues: list[ValidationIssue] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass
class NodeSpec[D: BaseModel, C]:
    """一个模型节点的固定部分。"""

    name: str  # "n1" … "n5"，也是配置文件里 nodes 的键
    draft_model: type[D]
    check: Callable[[D, C], CheckResult]
    # 默认用通用解析；分镜节点要“整体失败时逐个镜头解析”，所以可以替换
    parse: Callable[[str], tuple[D | None, list[ValidationIssue]]] | None = None
    # 程序能确定修好的小问题，检查前先修掉，返回修好的草稿和写给作者看的说明（ADR-022）
    autofix: Callable[[D, C], tuple[D, list[str]]] | None = None
    # 软问题：和硬性问题一起反馈重试，但重试用尽也不降级：在硬性检查通过的结果里保留软问题
    # 最少的一份交给作者（ADR-025）。用于“最好做到、做不到也能用”的要求，比如每集时长
    soft_check: Callable[[D, C], list[ValidationIssue]] | None = None


@dataclass
class Attempt:
    """一次模型调用的记录。"""

    reply: str
    issues: list[ValidationIssue]
    response: LLMResponse


@dataclass
class RepairOutcome[D: BaseModel]:
    draft: D | None  # 合格时有值
    warnings: list[str]
    last_issues: list[ValidationIssue]
    exhausted: bool  # True 表示重试用尽，调用方必须执行降级
    attempts: list[Attempt]
    selected_attempt: int | None = None

    def __post_init__(self) -> None:
        repair_completed(self)


# 评测对比 Prompt 变体时临时指向变体目录；用模块级变量是因为 load_prompt 在节点、
# 费用估算、调用记录里都被直接调用，逐层传参会改动一大片
_override_dir: Path | None = None


@contextmanager
def prompt_override(directory: Path) -> Iterator[None]:
    """在这个范围内，load_prompt 先读 directory 里的 Prompt，没有的节点回退到生产目录。"""
    global _override_dir
    previous = _override_dir
    _override_dir = directory
    try:
        yield
    finally:
        _override_dir = previous


def load_prompt(node: str, directory: Path | None = None) -> tuple[int, str]:
    """读取节点的 Prompt 文件，返回 (版本号, 正文)。首行必须是 <!-- version: N -->。"""
    path = (directory or PROMPTS_DIR) / f"{node}.md"
    if directory is None and _override_dir is not None and (_override_dir / f"{node}.md").exists():
        path = _override_dir / f"{node}.md"
    first_line, _, body = path.read_text(encoding="utf-8").partition("\n")
    match = _VERSION_LINE.fullmatch(first_line.strip())
    if match is None:
        raise ValueError(f"Prompt 文件 {node}.md 的首行必须是 <!-- version: N -->")
    version = int(match.group(1))
    prompt_loaded(node, version)
    return version, body.strip()


def render_input(data: dict[str, Any]) -> str:
    """把节点读入的内容整理成发给模型的文字。"""
    return json.dumps(data, ensure_ascii=False, indent=2)


def run_with_repair[D: BaseModel, C](
    spec: NodeSpec[D, C],
    context: C,
    system_prompt: str,
    user_prompt: str,
    llm: LLMClient,
    config: PipelineConfig,
) -> RepairOutcome[D]:
    """调用模型并检查；不合格就反馈重试，最多重试 config.max_repair_retries 次。

    网络故障（LLMError）不在这里处理，向上抛给运行器。
    """
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]
    attempts: list[Attempt] = []
    candidates: list[tuple[list[ValidationIssue], D, list[str], int]] = []  # 只差软问题的结果
    for _ in range(config.max_repair_retries + 1):
        with observe_content(spec.name, len(attempts) + 1, config):
            response = llm.complete(spec.name, messages)
            draft, issues, warnings = _parse_and_check(spec, context, response.text)
            if response.truncated and draft is None:
                # 被截断的输出解析失败时，真正的原因是太长，不能让模型误以为是格式写错了
                issues = [ValidationIssue("truncated", "", _TRUNCATED)]
            # 能解析就查软问题，和硬性问题一起反馈：第一次重试就让模型看到全部问题（ADR-025）
            soft: list[ValidationIssue] = []
            if draft is not None and spec.soft_check is not None:
                soft = spec.soft_check(draft, context)
            checked_content(issues, soft)
        attempts.append(Attempt(response.text, issues + soft, response))
        if draft is not None and not issues:
            if not soft:
                return RepairOutcome(draft, warnings, [], False, attempts, len(attempts))
            candidates.append((soft, draft, warnings, len(attempts)))
        if len(attempts) >= 2 and len(attempts) == config.max_repair_retries:
            messages = _fresh_messages(system_prompt, user_prompt, attempts, config)
        else:
            messages = _follow_up(messages, response.text, attempts, config)
    if candidates:
        return _keep_best_candidate(candidates, attempts)
    return RepairOutcome(None, [], attempts[-1].issues, True, attempts)


def _keep_best_candidate[D: BaseModel](
    candidates: list[tuple[list[ValidationIssue], D, list[str], int]], attempts: list[Attempt]
) -> RepairOutcome[D]:
    """重试用尽但有只差软问题的结果：取软问题最少的一份，一样多时取较新的，不降级。"""
    soft, draft, warnings, selected = min(reversed(candidates), key=lambda c: len(c[0]))
    places = "、".join(dict.fromkeys(i.where or "整体" for i in soft))
    note = (
        f"模型重试 {len(attempts) - 1} 次后仍有 {len(soft)} 处没有改好（{places}），"
        "已保留问题最少的一份结果，请作者处理"
    )
    return RepairOutcome(draft, [*warnings, note], [], False, attempts, selected)


def _follow_up(
    messages: list[dict[str, str]], reply: str, attempts: list[Attempt], config: PipelineConfig
) -> list[dict[str, str]]:
    """接着对话：带上模型上一次的输出和问题，让它只改有问题的地方。"""
    feedback = format_issues(attempts[-1].issues, limit=config.max_feedback_issues)
    unchanged = len(attempts) > 1 and attempts[-2].reply.strip() == reply.strip()
    instruction = f"{_UNCHANGED}\n{_RETRY_INSTRUCTION}" if unchanged else _RETRY_INSTRUCTION
    return [
        *messages,
        {"role": "assistant", "content": reply},
        {"role": "user", "content": f"{instruction}\n{feedback}"},
    ]


def _fresh_messages(
    system_prompt: str, user_prompt: str, attempts: list[Attempt], config: PipelineConfig
) -> list[dict[str, str]]:
    """从头生成：原始输入加上前面各次出过的问题（去重），不带模型之前的输出。"""
    seen = {(i.code, i.where, i.message): i for a in attempts for i in a.issues}
    feedback = format_issues(list(seen.values()), limit=config.max_feedback_issues)
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": f"{user_prompt}\n\n{_FRESH_INSTRUCTION}\n{feedback}"},
    ]


def _parse_and_check[D: BaseModel, C](
    spec: NodeSpec[D, C], context: C, text: str
) -> tuple[D | None, list[ValidationIssue], list[str]]:
    if spec.parse is not None:
        draft, issues = spec.parse(text)
    else:
        draft, issues = parse_json_as(spec.draft_model, text)
    if draft is None or issues:
        return None, issues, []
    notes: list[str] = []
    if spec.autofix is not None:
        draft, notes = spec.autofix(draft, context)
        program_repaired(bool(notes))
    result = spec.check(draft, context)
    return draft, result.issues, notes + result.warnings


def describe_failure[D: BaseModel](outcome: RepairOutcome[D]) -> list[str]:
    """降级时写给作者看的原因：重试了几次，最后一次还有哪些问题。"""
    reasons = [f"模型连续 {len(outcome.attempts)} 次输出不合格，已降级为保底结果，需要人工处理"]
    reasons += [f"{issue.where or '整体'}：{issue.message}" for issue in outcome.last_issues]
    return reasons
