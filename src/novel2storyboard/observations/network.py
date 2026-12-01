"""逻辑调用汇总与旧计费关联；不保留逐请求明细，不重试业务。"""

from __future__ import annotations

import time
from collections.abc import Callable
from functools import wraps
from typing import TYPE_CHECKING

from .context import isolated, model_name, uid, utc_now
from .generation import ContentAttempt, active_attempt

if TYPE_CHECKING:
    from novel2storyboard.pipeline.config import ModelSpec
    from novel2storyboard.pipeline.llm import LLMResponse


class LogicalCall:
    def __init__(self, attempt: ContentAttempt):
        self.attempt = attempt
        self.fields = {"logicalCallId": uid(), "contentAttemptId": attempt.id}
        self.started_at = utc_now()
        self.started = time.monotonic()
        self.requests = 0


@isolated
def _start() -> LogicalCall | None:
    attempt = active_attempt()
    if attempt is None:
        return None
    call = LogicalCall(attempt)
    attempt.call = call
    attempt.generation.batch.emit("logical_call_started", **call.fields, startedAt=call.started_at)
    return call


@isolated
def _finish(call: LogicalCall, outcome: str) -> None:
    call.attempt.generation.batch.emit(
        "logical_call_finished",
        **call.fields,
        startedAt=call.started_at,
        finishedAt=utc_now(),
        requestCount=call.requests,
        networkRetryCount=max(call.requests - 1, 0),
        elapsedMs=max(0.0, (time.monotonic() - call.started) * 1000),
        outcome=outcome,
    )


def observe_call[**P, R](function: Callable[P, R]) -> Callable[P, R]:
    @wraps(function)
    def call(*args: P.args, **kwargs: P.kwargs) -> R:
        logical = _start()
        try:
            response = function(*args, **kwargs)
        except Exception:
            if logical is not None:
                _finish(logical, "failed")
            raise
        else:
            if logical is not None:
                _finish(logical, "returned")
            return response

    return call


@isolated
def request_sent() -> None:
    attempt = active_attempt()
    if attempt is not None and attempt.call is not None:
        attempt.call.requests += 1


@isolated
def response_recorded(
    response: LLMResponse, spec: ModelSpec, legacy_call: str, cost: float
) -> None:
    attempt = active_attempt()
    if attempt is None or attempt.call is None:
        return
    batch = attempt.generation.batch
    known = response.usage_available
    batch.emit(
        "response_recorded",
        **attempt.call.fields,
        responseId=uid(),
        legacyCall=legacy_call,
        usageAvailable=known,
        inputTokens=response.input_tokens if known else None,
        outputTokens=response.output_tokens if known else None,
        estimatedCost=cost if known else None,
        currency="CNY",
        priceSnapshot={"inputPerMillion": spec.input_price, "outputPerMillion": spec.output_price},
        model=model_name(spec.name),
        executionMode="simulated" if batch.source == "fixture" else response.execution_mode,
    )
