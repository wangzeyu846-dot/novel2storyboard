"""评测阶段在 evalruns/ 之外发生的真实调用的费用凭据：冻结前的补生成、千问冒烟。

累计花费只扫 evalruns/ 下的调用记录（见 budget.call_records）。补生成的完整调用记录写在
runs/ 下的运行目录里（含对话，也不该复制进评测集），冒烟脚本根本不写调用记录，两者都会漏账。
所以每次真实调用后，另在 evalruns/<prep|smoke>/… 的 calls/ 里写一条精简记录：只有节点、
模型、tokens 和费用，不含对话。两处共用这一份写法。
"""

from pathlib import Path

from novel2storyboard.pipeline.config import PipelineConfig
from novel2storyboard.pipeline.llm import LLMClient, LLMResponse, Messages, cost_of
from novel2storyboard.pipeline.store import RunStore


def record_cost(ledger: Path, node: str, response: LLMResponse, cost: float) -> None:
    """ledger 是 evalruns/ 下的一个目录，记录写进它的 calls/。"""
    record = {
        "kind": "call",
        "node": node,
        "model": response.model,
        "input_tokens": response.input_tokens,
        "output_tokens": response.output_tokens,
        "cost": cost,
    }
    RunStore(ledger).record_call(node, record)


class LedgerLLM:
    """包在模型客户端外面：每次真实调用成功后记一条精简费用记录。只记这一次之后的调用，
    运行目录里以前的历史调用不是这一阶段花的钱，不进账。"""

    def __init__(self, inner: LLMClient, ledger: Path, config: PipelineConfig):
        self._inner, self._ledger, self._config = inner, ledger, config

    def complete(self, node: str, messages: Messages) -> LLMResponse:
        response = self._inner.complete(node, messages)
        record_cost(self._ledger, node, response, cost_of(response, self._config.model_for(node)))
        return response
