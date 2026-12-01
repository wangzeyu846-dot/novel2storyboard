"""用千问（n2s.toml 里 [models.qwen]，即 qwen4-max）发一条极短的请求，确认接入可用，打印用量和费用。

⚠️ 这个脚本会调用付费接口，会产生费用（远低于 0.01 元，大概率在新用户免费额度内）。运行前需要：
1. 用户明确同意；
2. 在项目根目录的 .env 里设置 DASHSCOPE_API_KEY；
3. 核对 n2s.toml 里 [models.qwen] 的 base_url。如果报错，请到百炼控制台复制带业务空间编号的地址，
   形如 https://{WorkspaceId}.cn-beijing.maas.aliyuncs.com/compatible-mode/v1，替换进去。

它不属于自动化测试，不会被 pytest 运行。用法：uv run python scripts/smoke_qwen.py
加 --yes 可跳过确认提示。
"""

import argparse
import json
import os
import sys
from pathlib import Path

from dotenv import dotenv_values

from novel2storyboard.eval.budget import EVAL_BUDGET, EvalBudgetGuard, spent
from novel2storyboard.eval.ledger import record_cost
from novel2storyboard.pipeline.config import ConfigError, load_config
from novel2storyboard.pipeline.cost import BudgetExceeded
from novel2storyboard.pipeline.llm import LLMError, Messages, OpenAICompatClient, cost_of

ROOT = Path(__file__).parent.parent
NODE = "judge_cross"  # 交叉评委节点，使用 [models.qwen]
MESSAGES: Messages = [
    {"role": "system", "content": "你是测试助手。"},
    {"role": "user", "content": '只回复 JSON：{"ok": true}'},
]
BASE_URL_HINT = (
    "如果是地址或业务空间相关的错误（比如 404、InvalidParameter 等），"
    "请到百炼控制台复制带业务空间编号的地址，"
    "形如 https://{WorkspaceId}.cn-beijing.maas.aliyuncs.com/compatible-mode/v1，"
    "改进 n2s.toml 里 [models.qwen] 的 base_url 后再试。"
)
# 回复只有 {"ok": true} 几个字；按 64 tokens 报“预计”，留足余量又不至于像上限那样吓人
TYPICAL_OUTPUT_TOKENS = 64


def _quote(max_output_tokens: int, input_price: float, output_price: float) -> tuple[float, float]:
    """报价：按字符数估算输入（字符数多于 token 数，偏保守）。

    返回 (预计费用, 最坏情况费用)：预计按典型输出长度算，最坏按输出打满 max_output_tokens 算。
    """
    input_chars = sum(len(m["content"]) for m in MESSAGES)
    worst = (input_chars * input_price + max_output_tokens * output_price) / 1_000_000
    typical = (input_chars * input_price + TYPICAL_OUTPUT_TOKENS * output_price) / 1_000_000
    return typical, worst


def main() -> int:
    parser = argparse.ArgumentParser(description="千问接入的冒烟验证（会产生费用）")
    parser.add_argument("--yes", action="store_true", help="跳过确认提示，直接调用")
    args = parser.parse_args()

    try:
        config = load_config(ROOT / "n2s.toml")
        spec = config.model_for(NODE)
    except ConfigError as exc:
        # 这里是读配置出错（文件缺失、字段不对），和地址无关，不提示改 base_url，免得误导
        print(f"配置有误：{exc}")
        return 1

    settings = config.nodes[NODE]
    typical, worst = _quote(settings.max_output_tokens, spec.input_price, spec.output_price)
    print(f"模型：{spec.name}（节点 {NODE}）")
    print(
        f"报价：预计约 {typical:.4f} 元，最坏情况（输出打满 {settings.max_output_tokens} tokens）约 {worst:.4f} 元"
    )

    # 冒烟也受评测阶段预算约束（ADR-020）：调用之前先看账，花满了就不再调用
    already = spent(ROOT / "evalruns")
    print(f"评测已花费 {already:.4f} 元 / 预算 {EVAL_BUDGET:g} 元")
    if already + typical > EVAL_BUDGET:
        print(f"加上这次预计约 {typical:.4f} 元会超过评测预算，已停止，没有调用模型。")
        return 1

    if not args.yes:
        try:
            answer = input("确认调用付费接口？输入 y 继续：")
        except EOFError:
            print("没有收到确认（当前不是交互式终端）。已取消；如需直接运行，请加 --yes。")
            return 1
        if answer.strip().lower() != "y":
            print("已取消，没有调用模型。")
            return 0

    env = {**dotenv_values(ROOT / ".env"), **os.environ}
    client = EvalBudgetGuard(OpenAICompatClient(config, env), config, already)
    try:
        response = client.complete(NODE, MESSAGES)
    except BudgetExceeded as exc:
        print(f"已停止：{exc}")
        return 1
    except ConfigError as exc:
        # 比如 .env 里没有 DASHSCOPE_API_KEY：还没发出请求，和地址无关
        print(f"配置有误：{exc}")
        return 1
    except LLMError as exc:
        print(f"调用失败：{exc}")
        print(BASE_URL_HINT)
        return 1
    cost = cost_of(response, spec)
    # 冒烟也是评测阶段的花费（ADR-020 第 6 条），记进 evalruns/，累计花费和报告才算得到它
    record_cost(ROOT / "evalruns" / "smoke", NODE, response, cost)

    try:
        json.loads(response.text)
        json_ok = "是"
    except json.JSONDecodeError:
        json_ok = "否"

    print(f"回复原文：{response.text}")
    print(f"回复是否为合法 JSON：{json_ok}")
    print(f"输入 tokens：{response.input_tokens}")
    print(f"输出 tokens：{response.output_tokens}")
    print(f"耗时：{response.seconds:.2f} 秒")
    print(f"估算费用：{cost:.4f} 元（已记入 evalruns/smoke/，计入评测阶段的累计花费）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
