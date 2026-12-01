"""核心报价结果：结构化分项供桌面复用，原有构造方式保持兼容。"""

from dataclasses import dataclass, field
from typing import Literal

CostScope = Literal["remaining", "next_gate"]


@dataclass(frozen=True)
class CostLine:
    node: str
    label: str
    model: str
    calls: int
    max_calls: int
    expected_cost: float
    max_cost: float


@dataclass
class CostEstimate:
    calls: int
    max_calls: int  # 只包含内容重试，不包含网络传输重试
    max_cost: float
    detail: str
    expected_cost: float
    lines: list[CostLine] = field(default_factory=list)
