"""白名单 JSON 原字节包，审核与人工处理信息写入独立中文说明。"""

import hashlib
import json
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

from pydantic import ValidationError

from novel2storyboard.pipeline.store import board_key, script_key
from novel2storyboard.schema import StoryBible
from novel2storyboard.server.errors import ServiceError
from novel2storyboard.server.export_capture import ExportCapture
from novel2storyboard.server.export_document import build_export_document
from novel2storyboard.server.export_labels import display_warnings
from novel2storyboard.server.export_limits import check_export_size
from novel2storyboard.server.export_models import ExportDocument, ExportSelection
from novel2storyboard.server.views.episode import episode_view


def _invalid() -> ServiceError:
    return ServiceError(409, "export_changed", "export", "导出内容或选择不一致，请刷新预览后重试。")


def _originals(
    capture: ExportCapture, document: ExportDocument, selection: ExportSelection
) -> dict[str, bytes]:
    try:
        selection = ExportSelection.model_validate(selection.model_dump())
        if selection.format != "json" or not selection.episode_ids:
            raise _invalid()
        expected = build_export_document(capture, selection)
        # 显示 DTO 不携带内部集号，不能通过中文标题猜文件，也不能套用另一份审核说明。
        if expected.model_dump(exclude={"exported_at"}) != document.model_dump(
            exclude={"exported_at"}
        ):
            raise _invalid()
        names = ["review1/bible.json", *(f"n5/{eid}.json" for eid in selection.episode_ids)]
        return {name: capture.original_files[name] for name in names}
    except (ValidationError, KeyError):
        raise _invalid() from None


def _episode_notes(
    capture: ExportCapture, document: ExportDocument, selection: ExportSelection
) -> list[dict]:
    data = capture.data
    notes = []
    for eid, episode in zip(selection.episode_ids, document.episodes, strict=True):
        reasons = [data.store.state(key).stale_reason for key in (script_key(eid), board_key(eid))]
        reasons = list(dict.fromkeys(reason for reason in reasons if reason))
        view = episode_view(data.store, eid, data.source, data.config)
        notes.append(
            {
                "文件": f"n5/{eid}.json",
                "集": episode.label,
                "标题": episode.title,
                "审核状态": episode.status_label,
                "提示": episode.warnings,
                "过期原因": display_warnings(view, reasons),
                "镜头标记": [
                    {"场": scene.label, "镜号": shot.label, "标记": shot.markers}
                    for scene in episode.scenes
                    for shot in scene.shots
                    if shot.markers
                ],
            }
        )
    return notes


def _readme(info: dict) -> bytes:
    lines = [
        info["说明"],
        "",
        f"作品：{info['作品名']}",
        f"导出时间：{info['导出时间']}",
        "原 JSON 保持原样；当前有效审核状态以本说明和导出说明.json 为准。",
    ]
    for episode in info["剧集"]:
        lines.extend(["", f"{episode['集']} · {episode['标题']}：{episode['审核状态']}"])
        lines.extend(episode["过期原因"] + episode["提示"])
        for shot in episode["镜头标记"]:
            lines.append(f"{shot['场']} · {shot['镜号']}：{'；'.join(shot['标记'])}")
    return ("\n".join(lines) + "\n").encode("utf-8")


def build_json_bundle(
    capture: ExportCapture, document: ExportDocument, selection: ExportSelection
) -> bytes:
    check_export_size(len(document.model_dump_json().encode("utf-8")))
    originals = _originals(capture, document, selection)
    check_export_size(sum(map(len, originals.values())))
    try:
        bible = StoryBible.model_validate_json(originals["review1/bible.json"])
    except ValidationError:
        raise _invalid() from None
    if any(item.reference_images for item in [*bible.characters, *bible.locations]):
        raise ServiceError(
            422, "export_images_unsupported", "export", "设定库包含尚不支持导出的图片引用。"
        )
    info = {
        "说明": "含未确认内容，不代表最终审核结果"
        if document.has_unconfirmed
        else "所选集均已确认",
        "说明格式版本": 1,
        "原始数据格式版本": bible.schema_version,
        "作品名": document.project_name,
        "导出时间": document.exported_at,
        "是否示例": document.is_example,
        "包含未确认": document.has_unconfirmed,
        "提示": document.warnings,
        "剧集": _episode_notes(capture, document, selection),
        "原文件": {
            name: hashlib.sha256(content).hexdigest() for name, content in originals.items()
        },
    }
    contents = {
        **originals,
        "导出说明.json": (json.dumps(info, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
        "请先阅读.txt": _readme(info),
    }
    check_export_size(sum(map(len, contents.values())))
    output = BytesIO()
    with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
        for name, content in contents.items():
            archive.writestr(name, content)
    content = output.getvalue()
    check_export_size(len(content))
    return content
