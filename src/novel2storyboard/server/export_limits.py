"""生成器共用内存交付上限，超过时整次拒绝，不交付截断内容。"""

from novel2storyboard.server.errors import ServiceError

MAX_EXPORT_BYTES = 16 * 1024 * 1024
MAX_ENVELOPE_BYTES = 24 * 1024 * 1024


def check_export_size(size: int) -> None:
    if size > MAX_EXPORT_BYTES:
        raise ServiceError(
            413, "export_too_large", "export", "导出内容超过大小限制，请减少所选集数后重试。"
        )


def check_envelope_size(size: int) -> None:
    if size > MAX_ENVELOPE_BYTES:
        raise ServiceError(
            413, "export_too_large", "export", "导出响应超过大小限制，请减少所选集数后重试。"
        )
