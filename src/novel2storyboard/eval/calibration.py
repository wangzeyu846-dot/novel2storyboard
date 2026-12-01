"""人工校准：导出打分表格给作者看，导回来算评委和人的一致程度。

作者逐条看大模型评委的分数，标“同意/不同意”；一致程度高，评委的分数才值得信。
表格用 utf-8-sig 编码，Excel 和 Numbers 能直接打开；作者另存时带不带 BOM 都能读回来。
"""

import contextlib
import csv
import io
import os
import random
import re
from collections.abc import Callable
from pathlib import Path

from novel2storyboard.eval.agreement import Agreement, Pair, node_of, scores_by_key, stats
from novel2storyboard.eval.results import ResultRow
from novel2storyboard.schema.common import StrictModel

COL_NO, COL_NOVEL, COL_KEY, COL_METRIC = "编号", "作品", "产物", "指标"
COL_SCORE, COL_REASON = "评委分数", "评委理由"
COL_AGREE, COL_MINE = "同意吗(是/否)", "我的分数"
COL_REVISE, COL_COUNT = "要改吗(是/否)", "改几处"
HEADER = [
    COL_NO,
    COL_NOVEL,
    COL_KEY,
    COL_METRIC,
    COL_SCORE,
    COL_REASON,
    COL_AGREE,
    COL_MINE,
    COL_REVISE,
    COL_COUNT,
]
MIN_PER_NODE = 3
_YES = {"是", "同意", "y", "yes", "√", "✓"}
_NO = {"否", "不同意", "n", "no", "×", "✗"}
_NUMBER = re.compile(r"^(\d+(?:\.\d+)?)\s*分?$")
_SPOKEN_SCORE = re.compile(r"([1-5])\s*分")


class HumanLabel(StrictModel):
    row_no: int  # 表格里的行号（表头是第 1 行），出问题时方便作者定位
    novel: str
    key: str
    metric: str
    agree: bool
    # 人工分数，导入时就固定下来：填了“我的分数”用它；选“同意”且没填，用表格里“评委分数”
    # 那一列（作者当时看到并同意的分数）。之后和任何评委比较都用它，不从被比较的评委补值
    my_score: int
    revise: bool | None
    revise_count: int | None
    count_invalid: bool = False  # “改几处”写坏了：和“没填”不同，这一集不进“要改几处”的统计


# ---- 导出 ----


def export_sheet(
    rows: list[ResultRow], path: Path, n: int = 30, seed: int = 0, variant: str = "frozen"
) -> None:
    """从 judge 评的正常结果里抽样；每个节点至少 3 条，且包含该节点的最低分和最高分。

    表格里没有 variant 列，所以只用一个 variant，否则作者分不清同一产物的几行是哪次评的。
    """
    rows = [row for row in rows if row.variant == variant]
    scores_by_key(rows, "judge")  # 同一（作品、产物、指标）重复时在这里报错
    entries = [
        (row, metric, score)
        for row in rows
        if row.judge_node == "judge" and row.status == "ok"
        for metric, score in row.scores.items()
    ]
    if not entries:
        raise ValueError(f"没有可抽样的评委结果（variant={variant}，只取 judge 评的正常行）")
    picked = _sample(entries, n, random.Random(seed))
    picked.sort(key=lambda e: (node_of(e[0].key), e[0].novel, e[0].key, e[1]))
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(HEADER)
    for number, (row, metric, score) in enumerate(picked, start=1):
        notes = row.judge_notes.get(metric, "")
        writer.writerow([number, row.novel, row.key, metric, score, notes, "", "", "", ""])
    write_safely(path, buffer.getvalue(), encoding="utf-8-sig")


def write_safely(path: Path, text: str, encoding: str = "utf-8") -> None:
    """先写临时文件再改名：写到一半失败时原有文件不受影响。写不了就给带路径的中文错误。"""
    temp = path.with_name(path.name + ".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with temp.open("w", encoding=encoding, newline="") as file:
            file.write(text)
        os.replace(temp, path)
    except OSError as exc:
        with contextlib.suppress(OSError):  # 清理失败不影响报错，原有文件反正没动过
            temp.unlink(missing_ok=True)
        raise ValueError(f"写不了 {path}：{exc.strerror or exc}") from exc


def _sample(entries: list, n: int, rng: random.Random) -> list:
    order = list(range(len(entries)))
    rng.shuffle(order)  # 同分时由种子决定先选谁
    by_node: dict[str, list[int]] = {}
    for i in order:
        by_node.setdefault(node_of(entries[i][0].key), []).append(i)
    chosen: list[int] = []
    for node in sorted(by_node):
        group = by_node[node]
        picks = [min(group, key=lambda i: entries[i][2]), max(group, key=lambda i: entries[i][2])]
        picks = list(dict.fromkeys(picks))
        picks += [i for i in group if i not in picks][: max(0, MIN_PER_NODE - len(picks))]
        chosen += picks
    rest = [i for i in order if i not in chosen]
    chosen += rest[: max(0, n - len(chosen))]
    return [entries[i] for i in chosen]


# ---- 导入 ----


def import_sheet(path: Path) -> tuple[list[HumanLabel], list[str]]:
    """返回成功解析的行和中文问题列表；整行为空跳过，多出的列忽略。"""
    try:
        text = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        raise ValueError(f"找不到表格文件 {path}")
    except UnicodeDecodeError:
        raise ValueError(
            f"表格 {path} 不是 UTF-8 编码，请在 Excel 里另存为“CSV UTF-8（逗号分隔）”格式"
        )
    except OSError as exc:  # 路径是目录、没有读取权限等
        raise ValueError(f"读不了表格文件 {path}：{exc.strerror or exc}")
    reader = csv.reader(io.StringIO(text, newline=""))
    header = [cell.strip() for cell in next(reader, [])]
    missing = [c for c in (COL_NOVEL, COL_KEY, COL_METRIC, COL_AGREE) if c not in header]
    if missing:
        return [], [f"表头缺少这些列：{'、'.join(missing)}（请不要改表头）"]
    labels: list[HumanLabel] = []
    problems: list[str] = []
    for number, cells in enumerate(reader, start=2):
        if not any(cell.strip() for cell in cells):
            continue
        cell = {name: _cell(cells, header, name) for name in header}
        notes: list[str] = []
        try:
            labels.append(_label(number, cell, notes))
        except ValueError as exc:
            notes.append(str(exc))
        problems += [f"第 {number} 行：{note}" for note in notes]
    return labels, problems


def _cell(cells: list[str], header: list[str], name: str) -> str:
    index = header.index(name)
    return cells[index].strip() if index < len(cells) else ""


def _label(number: int, cell: dict[str, str], notes: list[str]) -> HumanLabel:
    """评分部分写坏了整行作废（抛错）；“要改吗”“改几处”写坏只记进 notes，不连累评分。"""
    agree_text = cell[COL_AGREE]
    # 设计文档里的口语写法“不同意，我认为是4分”：按“否”读，分数取句子里的数
    spoken = agree_text.startswith("不同意") and len(agree_text) > len("不同意")
    agree = False if spoken else _yes_no(agree_text, COL_AGREE)
    if agree is None:
        raise ValueError(f"「{COL_AGREE}」没填，请填“是”或“否”")
    mine = _score(cell.get(COL_MINE, ""))
    if mine is None and spoken:
        found = _SPOKEN_SCORE.search(agree_text)
        mine = int(found.group(1)) if found else None
    if mine is None and not agree:
        raise ValueError(f"选了“否”，请在「{COL_MINE}」填你认为的分数（1～5）")
    if agree and mine is not None and cell.get(COL_SCORE, "") not in ("", str(mine)):
        notes.append(f"选了“是”，但「{COL_MINE}」和评委分数不同，以「{COL_MINE}」为准")
    if mine is None:
        mine = _agreed_score(cell.get(COL_SCORE, ""))
    count_notes: list[str] = []
    count = _soft(lambda: _count(cell.get(COL_COUNT, "")), count_notes)
    notes += count_notes
    return HumanLabel(
        row_no=number,
        novel=cell[COL_NOVEL],
        key=cell[COL_KEY],
        metric=cell[COL_METRIC],
        agree=agree,
        my_score=mine,
        revise=_soft(lambda: _yes_no(cell.get(COL_REVISE, ""), COL_REVISE), notes),
        revise_count=count,
        count_invalid=bool(count_notes),
    )


def _agreed_score(text: str) -> int:
    """选了“同意”又没填自己的分数：人工分数就是作者当时看到的评委分数。"""
    if text.isdigit() and 1 <= int(text) <= 5:
        return int(text)
    raise ValueError(
        f"选了“是”但没填「{COL_MINE}」，「{COL_SCORE}」又不是 1～5 的整数（现在是“{text}”），"
        "不知道你同意的是几分，这一行不计入"
    )


def _soft[T](parse: Callable[[], T | None], notes: list[str]) -> T | None:
    """解析次要列：出错时记下问题、当作没填。"""
    try:
        return parse()
    except ValueError as exc:
        notes.append(str(exc))
        return None


def _count(text: str) -> int | None:
    if text and not text.isdigit():
        raise ValueError(f"「{COL_COUNT}」应该是整数，现在是“{text}”")
    return int(text) if text else None


def _yes_no(text: str, column: str) -> bool | None:
    if not text:
        return None
    if text.lower() in _YES:
        return True
    if text.lower() in _NO:
        return False
    raise ValueError(f"「{column}」只能填“是”或“否”，现在是“{text}”")


def _score(text: str) -> int | None:
    """接受“4”“4分”“4.0”；其余（比如“好”、3.5、6）报错。"""
    if not text:
        return None
    match = _NUMBER.match(text)
    value = float(match.group(1)) if match else None
    if value is None or value != int(value) or not 1 <= value <= 5:
        raise ValueError(f"「{COL_MINE}」应该是 1～5 的整数（如“4”或“4分”），现在是“{text}”")
    return int(value)


# ---- 一致程度 ----


def agreement(
    labels: list[HumanLabel], rows: list[ResultRow], judge_node: str, variant: str = "frozen"
) -> Agreement:
    """人工和评委：评委分数取结果行里对应 judge_node、variant 的；人工分数是导入时固定的那个。"""
    judged = scores_by_key([row for row in rows if row.variant == variant], judge_node)
    pairs: list[Pair] = []
    for label in labels:
        score = judged.get((label.novel, label.key, label.metric))
        if score is None:
            continue
        pairs.append((f"{node_of(label.key)}/{label.metric}", label.my_score, score))
    return stats(pairs)
