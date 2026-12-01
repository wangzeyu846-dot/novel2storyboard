"""用真实模型跑一次“章节理解”（只跑示例小说的第 1 章），打印用量和费用。

⚠️ 这个脚本会调用付费接口，会产生费用（预计不到 0.1 元）。运行前需要：
1. 用户明确同意；
2. 在项目根目录的 .env 里设置 DEEPSEEK_API_KEY；
3. 把 n2s.example.toml 复制为 n2s.toml，并核对里面的价格。

它不属于自动化测试，不会被 pytest 运行。用法：uv run python scripts/smoke_real_llm.py
"""

import os
from pathlib import Path

from dotenv import dotenv_values

from novel2storyboard.pipeline.config import load_config
from novel2storyboard.pipeline.llm import OpenAICompatClient, cost_of
from novel2storyboard.pipeline.nodes.n0_preprocess import preprocess
from novel2storyboard.pipeline.nodes.n1_understand import run_n1

ROOT = Path(__file__).parent.parent


def main() -> None:
    config = load_config(ROOT / "n2s.toml")
    novel = (ROOT / "tests/fixtures/pipeline/novel_3ch.txt").read_text(encoding="utf-8")
    chapter = preprocess(novel).chapter(1)
    client = OpenAICompatClient(config, {**dotenv_values(ROOT / ".env"), **os.environ})
    understanding, outcome = run_n1(chapter, [], client, config)
    spec = config.model_for("n1")
    for index, attempt in enumerate(outcome.attempts, start=1):
        response = attempt.response
        print(
            f"第 {index} 次调用：输入 {response.input_tokens} tokens，输出 {response.output_tokens} tokens，"
            f"耗时 {response.seconds:.1f} 秒，费用约 {cost_of(response, spec):.4f} 元，"
            f"问题 {len(attempt.issues)} 条"
        )
    print("是否降级：", understanding.degraded)
    for point in understanding.plot_points:
        print(f"  {point.plot_point_id} [{point.importance.value}] {point.summary}")


if __name__ == "__main__":
    main()
