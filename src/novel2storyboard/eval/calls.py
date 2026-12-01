"""读取运行目录里的调用记录，并找出一个产物“最近一次生成”的那些记录。

冻结评测集（记录各产物的 Prompt 版本）和程序指标（统计调用）都要回答同一个问题：
“这个产物最近一次生成，到底有哪些调用？”所以放在一处，避免两边各写一份而口径不一。
"""

import json
from pathlib import Path

CALLS_DIR = "calls"


def read_call_records(calls: Path) -> dict[str, list[tuple[int, dict]]]:
    """按产物的键分组读出调用记录，每条带文件序号。目录不存在时返回空。"""
    by_key: dict[str, list[tuple[int, dict]]] = {}
    for path in sorted(calls.glob("*.json")) if calls.is_dir() else []:
        name, _, index = path.stem.rpartition(".")
        if not index.isdigit():
            continue
        record = json.loads(path.read_text(encoding="utf-8"))
        by_key.setdefault(name.replace("__", "/"), []).append((int(index), record))
    return by_key


def latest_generation(records: list[tuple[int, dict]]) -> tuple[list[dict], dict | None]:
    """返回最近一次生成的（call 记录列表，结尾的 summary）。

    一次生成 = 若干条 call（含修复重试）加结尾的一条 summary。
    最后一条 summary 之后的 call 属于还没结束的生成，不算；
    完全没有 summary（比如中途失败）时退而求其次，用现有的全部 call，summary 为 None。
    """
    generations: list[tuple[list[dict], dict]] = []
    current: list[dict] = []
    for _, record in sorted(records, key=lambda item: item[0]):
        if record.get("kind") != "summary":
            current.append(record)
        elif current:
            generations.append((current, record))
            current = []
    if generations:
        return generations[-1]
    return current, None


def generation_finished(records: list[tuple[int, dict]]) -> bool:
    """调用记录以一条 summary 结尾：最近一次生成已经走完（成功或降级都算），没有半截的调用。"""
    ordered = sorted(records, key=lambda item: item[0])
    return bool(ordered) and ordered[-1][1].get("kind") == "summary"
