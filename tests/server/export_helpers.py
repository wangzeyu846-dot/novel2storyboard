"""导出测试只使用已有免费夹具和临时目录。"""

from pathlib import Path

from novel2storyboard.server.export_models import ExportSelection

EXAMPLE = Path(__file__).parents[2] / "desktop/packaging/examples/webnovel"


def capture(case):
    from novel2storyboard.server.export_capture import capture_export

    projects, store, *_ = case
    return capture_export(projects, store.root.name)


def selection(*, ids=None, unconfirmed=True, format="xlsx"):
    return ExportSelection(format=format, episode_ids=ids, include_unconfirmed=unconfirmed)


def preview(case, **kwargs):
    from novel2storyboard.server.export_service import ExportService

    projects, store, *_ = case
    return ExportService(projects).preview(store.root.name, selection(**kwargs))


def document(case, **kwargs):
    from novel2storyboard.server.export_document import build_export_document

    return build_export_document(capture(case), selection(**kwargs))


def tree(root):
    return {
        p.relative_to(root).as_posix(): p.read_bytes() if p.is_file() else None
        for p in root.rglob("*")
    }
