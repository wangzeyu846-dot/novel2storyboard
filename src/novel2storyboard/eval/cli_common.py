"""评测命令共用的部分：评测运行目录、调用模型之前的报价关口、带预算保护的模型客户端。

从 cli.py 拆出（只搬家），补生成命令（cli_prepare.py）也要用。
"""

import argparse
import os
from collections.abc import Callable
from pathlib import Path

from dotenv import dotenv_values

from novel2storyboard.eval.budget import EvalBudgetGuard, spent, within_budget
from novel2storyboard.pipeline.config import PipelineConfig
from novel2storyboard.pipeline.cost import CostEstimate
from novel2storyboard.pipeline.llm import LLMClient, OpenAICompatClient

Out = Callable[[str], None]
Ask = Callable[[str], str]
# 所有评测运行都放在这里：累计花费按这个目录汇总，实验目录放在别处就会漏算
EVALRUNS_DIR = Path("evalruns")


def gate(
    estimate: CostEstimate, args: argparse.Namespace, out: Out, ask: Ask, *, hint: str
) -> int | None:
    """调用模型之前的报价、预算和确认。返回退出码表示到此为止，返回 None 表示可以调用。"""
    if not within_budget(estimate, EVALRUNS_DIR, out, hint=hint):
        return 1
    if not (args.yes or ask("继续吗？输入 y 确认：").strip().lower() == "y"):
        out("没有确认报价，未调用模型")
        return 0
    return None


def real_client(llm: LLMClient | None, config: PipelineConfig) -> LLMClient:
    return llm or OpenAICompatClient(config, {**dotenv_values(".env"), **os.environ})


def guarded(inner: LLMClient, config: PipelineConfig) -> LLMClient:
    # 报价按预计费用放行，运行中靠累计费用保护兜底，保证评测总花费不越过预算
    return EvalBudgetGuard(inner, config, spent(EVALRUNS_DIR))
