"""审核点 1 草稿的准备与保存；准备阶段不写文件。"""

from collections.abc import Callable

from pydantic import BaseModel, ValidationError

from novel2storyboard.pipeline.edits import save_draft
from novel2storyboard.pipeline.store import ArtifactError, RunStore
from novel2storyboard.schema.common import ValidationIssue
from novel2storyboard.schema.parse import validation_error_issues


class DraftValidationError(ValueError):
    """保留产物键和核心结构问题，由上层决定如何展示及定位。"""

    def __init__(self, key: str, issues: list[ValidationIssue]):
        super().__init__("；".join(i.message for i in issues))
        self.key = key
        self.issues = issues


def prepare_draft[T: BaseModel](
    store: RunStore, key: str, model_cls: type[T], change: Callable[[T], None]
) -> T:
    """重读最新草稿并准备改动；格式失败抛结构化问题，业务问题留给核心重查。"""
    draft = store.read(key, model_cls)
    try:
        change(draft)
        # 属性赋值不触发校验；完整模型重查也能发现联动删除造成的空列表。
        return model_cls.model_validate(draft.model_dump())
    except ValidationError as exc:
        raise DraftValidationError(key, validation_error_issues(exc, model_cls)) from exc


def edit_draft[T: BaseModel](
    store: RunStore, key: str, model_cls: type[T], change: Callable[[T], None]
) -> str | None:
    """保存成功返回 None，否则返回给作者看的原因（此时不写文件）。"""
    try:
        checked = prepare_draft(store, key, model_cls, change)
    except ArtifactError as exc:
        return f"文件读不出来：{exc}"
    except DraftValidationError as exc:
        return str(exc)
    except (ValueError, StopIteration) as exc:
        return f"保存失败：{exc}" if str(exc) else "找不到要修改的那一项，可能已被删除，请刷新页面"
    save_draft(store, key, checked)
    return None
