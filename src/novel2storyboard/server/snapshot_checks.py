"""读取快照的结构检查与诊断净化，作者正文不参与日志脱敏。"""

import re

from pydantic import BaseModel

from novel2storyboard.pipeline.episode_io import load_episode
from novel2storyboard.pipeline.nodes.n0_preprocess import Source
from novel2storyboard.pipeline.nodes.n3_plan import EpisodePlan
from novel2storyboard.pipeline.nodes.n4_script import Script
from novel2storyboard.pipeline.store import (
    BIBLE,
    BIBLE_DRAFT,
    PLAN,
    PLAN_DRAFT,
    SOURCE,
    RunStore,
    chapter_key,
)
from novel2storyboard.pipeline.units import Stage2
from novel2storyboard.schema import StoryBible
from novel2storyboard.schema.common import ValidationIssue
from novel2storyboard.server.dto import Issue

_CHINESE = re.compile(r"[\u3400-\u9fff]")
_PRIVATE = re.compile(
    r"https?://|file://|/(?:Users|home|private|tmp|var)/|[A-Z]:[\\/]|\\\\"
    r"|Bearer[\s\ufeff]|sk-[\w-]"
    r"|(?:token|authorization|api[_ -]?key)[\s\ufeff]*[:=：]"
    r"|[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff]",
    re.IGNORECASE,
)
_ISSUE_CODE = re.compile(r"[a-z][a-z0-9_]{0,100}")
_ISSUE_WHERE = re.compile(r"[A-Za-z0-9_.\[\]/-]{0,256}")
_CHAPTER_LABEL = re.compile(r"第 ([0-9]{1,9}) 章的理解结果")
_DRAFT_LABELS = {"设定库草稿": BIBLE_DRAFT, "分集计划": PLAN_DRAFT}


def diagnostic(value: str) -> str:
    # Electron 用 UTF-16 代码单元计算长度，表情符号等字符可能占两个单元。
    if (
        not _CHINESE.search(value)
        or _PRIVATE.search(value)
        or len(value.encode("utf-16-le")) > 8192
    ):
        return "历史提示含内部信息，已隐藏，请重新检查对应产物。"
    return value


def issue_view(issue: ValidationIssue) -> Issue:
    # 核心校验用中文标题定位草稿，桌面用产物键和相对字段路径定位同一内容。
    label, separator, fields = issue.where.partition("：")
    chapter = _CHAPTER_LABEL.fullmatch(label)
    artifact = chapter_key(int(chapter[1])) if chapter else _DRAFT_LABELS.get(label)
    where = fields if separator else label
    if (
        not _ISSUE_WHERE.fullmatch(where)
        or where.startswith("/")
        or ".." in where
        or _PRIVATE.search(where)
    ):
        where = ""
    if artifact and where and "/" not in where:
        path = f"{artifact}.{where}"
        where = path if _ISSUE_WHERE.fullmatch(path) else artifact
    return Issue(
        code=issue.code if _ISSUE_CODE.fullmatch(issue.code) else "validation_issue",
        where=where or artifact or "review1",
        message=diagnostic(issue.message),
    )


def check_artifacts(store: RunStore) -> None:
    store.read(SOURCE, Source)
    models = {
        PLAN_DRAFT: EpisodePlan,
        BIBLE: StoryBible,
        PLAN: EpisodePlan,
    }
    for key in store.files:
        if key in models:
            store.read(key, models[key])
        elif key.startswith("n4/"):
            script = store.read(key, Script)
            # 错放的剧本会使后续分集查找失效，需在刷新任何状态前拒绝。
            if script.episode_id != key.removeprefix("n4/"):
                raise ValueError("剧本正文与文件所属的集编号不一致。")
        elif key.startswith("n5/"):
            load_episode(store, key)
    # 章节理解与设定库草稿沿用逐项报错，不能遮住其余可供审核的卡片。
    # 已生成的正式剧集文件消失与尚未生成不同，不能伪装成 pending。
    for key in store.keys("n4/") + store.keys("n5/"):
        if (
            not key.endswith(".pristine")
            and store.state(key).status.value not in {"pending", "failed"}
            and not store.exists(key)
        ):
            raise ValueError("已生成的剧集产物缺失。")
    if store.exists(PLAN):
        Stage2.load(store)


def clean_diagnostics(value):
    """只处理诊断字段，不清洗故事中合法出现的网址或文件名。"""
    if isinstance(value, BaseModel):
        value = value.model_dump(by_alias=False)
    if isinstance(value, list):
        return [clean_diagnostics(item) for item in value]
    if isinstance(value, tuple):
        return tuple(clean_diagnostics(item) for item in value)
    if not isinstance(value, dict):
        return value
    result = {}
    for key, item in value.items():
        if key in {"character_names", "characterNames"}:
            # 姓名表的键是作品数据；旧作品的角色编号也可能恰好叫 message。
            result[key] = item
        elif key in {"warnings", "issues", "legacy_warnings", "legacyWarnings"} and isinstance(
            item, list
        ):
            result[key] = [
                diagnostic(v) if isinstance(v, str) else clean_diagnostics(v) for v in item
            ]
        elif key in {"message", "failure", "stale_reason", "staleReason"} and isinstance(item, str):
            result[key] = diagnostic(item)
        else:
            result[key] = clean_diagnostics(item)
    return result
