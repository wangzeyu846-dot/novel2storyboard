"""重新捕获并核对预览版本，内存结果只交付给受信主进程。"""

import base64
import hashlib

from novel2storyboard.server.errors import ServiceError
from novel2storyboard.server.export_capture import ExportCapture, capture_export
from novel2storyboard.server.export_files import changed
from novel2storyboard.server.export_limits import check_envelope_size, check_export_size
from novel2storyboard.server.export_models import (
    ExportDocument,
    ExportRequest,
    ExportSelection,
    PreparedBinaryExport,
    PreparedExport,
    PreparedPdfExport,
)
from novel2storyboard.server.projects import ProjectService


def checked_document(capture: ExportCapture, selection: ExportSelection) -> ExportDocument:
    from novel2storyboard.server.export_document import build_export_document

    document = build_export_document(capture, selection)
    check_export_size(len(document.model_dump_json(by_alias=True).encode("utf-8")))
    return document


def prepare_export(
    projects: ProjectService, project_id: str, request: ExportRequest
) -> PreparedExport:
    from novel2storyboard.server.export_json import build_json_bundle
    from novel2storyboard.server.export_service import preview_capture
    from novel2storyboard.server.export_xlsx import build_xlsx

    request = ExportRequest.model_validate(request.model_dump())
    selection = ExportSelection.model_validate(request.model_dump(exclude={"revision"}))
    try:
        capture = capture_export(projects, project_id)
    except ServiceError as error:
        # 对话框打开期间作品被移除或损坏时，同样不能沿用旧预览继续交付。
        if error.issues[0].code in {
            "project_not_found",
            "missing_project",
            "project_unreadable",
            "invalid_storage",
        }:
            raise changed() from None
        raise
    preview, _ = preview_capture(capture, selection)
    if preview.revision != request.revision:
        raise changed()
    document = checked_document(capture, preview.selection)
    common = {
        "file_name": preview.suggested_file_name,
        "episode_count": preview.selected_episode_count,
        "warnings": preview.warnings,
    }
    if selection.format == "pdf":
        result = PreparedPdfExport(kind="pdf", document=document, **common)
    else:
        content = (
            build_xlsx(document)
            if selection.format == "xlsx"
            else build_json_bundle(capture, document, preview.selection)
        )
        check_export_size(len(content))
        result = PreparedBinaryExport(
            kind=selection.format,
            content_base64=base64.b64encode(content).decode("ascii"),
            byte_length=len(content),
            sha256=hashlib.sha256(content).hexdigest(),
            **common,
        )
    check_envelope_size(len(result.model_dump_json(by_alias=True).encode("utf-8")))
    return result
