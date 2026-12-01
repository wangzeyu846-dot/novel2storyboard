"""旧 call/summary 的纯内存投影；不返回正文，不猜批次或发生日期。"""

import json
import math
import re
from dataclasses import dataclass

NAME = re.compile(
    r"(?P<unit>n[1-6]__(?:ch[0-9]{2,6}|bible_draft|plan_draft|E[0-9]{2,6}))\.[0-9]{3,9}\.json"
)


@dataclass(frozen=True)
class LegacyRecord:
    name: str
    kind: str = "invalid"
    unit: str = "unknown"
    node: str = "unknown"
    model: str = "unknown"
    input_tokens: int | None = None
    output_tokens: int | None = None
    cost: float | None = None
    seconds: float | None = None
    attempts: int | None = None
    first_pass: bool | None = None
    simulated: bool = False


def number(value: object, *, token: bool = False) -> float | int | None:
    if type(value) not in ((int,) if token else (int, float)):
        return None
    if not 0 <= value <= 2**53 - 1 or not math.isfinite(value) or (token and value == 0):
        return None
    return value


def parse_legacy(name: str, payload: bytes) -> LegacyRecord:
    """未知字段只被丢弃；即使异常也不回传原始载荷或任意文件名。"""
    match = NAME.fullmatch(name)
    if match is None:
        return LegacyRecord("unknown")
    unit = match["unit"].replace("__", "/")
    invalid = LegacyRecord(name, unit=unit, node=unit[:2])
    try:
        data = json.loads(payload)
    except (ValueError, UnicodeError, RecursionError):
        return invalid
    if not isinstance(data, dict):
        return invalid
    if data.get("kind") == "call":
        if data.get("node") != unit[:2]:
            return invalid
        model = data.get("model")
        model = (
            model
            if isinstance(model, str) and re.fullmatch(r"[a-z0-9.-]{1,64}", model)
            else "unknown"
        )
        return LegacyRecord(
            name,
            "call",
            unit,
            unit[:2],
            model,
            number(data.get("input_tokens"), token=True),
            number(data.get("output_tokens"), token=True),
            number(data.get("cost")),
            number(data.get("seconds")),
            simulated=model == "fake",
        )
    if data.get("kind") != "summary":
        return invalid
    attempts, exhausted = data.get("attempts"), data.get("exhausted")
    if type(exhausted) is not bool or not isinstance(attempts, list) or len(attempts) > 10000:
        return invalid
    for issues in attempts:
        if not isinstance(issues, list) or any(
            not isinstance(i, dict)
            or not all(isinstance(i.get(k), str) for k in ("code", "where", "message"))
            for i in issues
        ):
            return invalid
    return LegacyRecord(
        name,
        "summary",
        unit,
        unit[:2],
        attempts=len(attempts),
        first_pass=bool(len(attempts) == 1 and not attempts[0] and not exhausted),
    )
