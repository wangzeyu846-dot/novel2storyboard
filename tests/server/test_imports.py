"""预览只切章，不创建作品；所有输入统一以 UTF-8 字节数限额。"""

import pytest

from novel2storyboard.pipeline.nodes.n0_preprocess import preprocess
from novel2storyboard.server.errors import ServiceError
from novel2storyboard.server.imports import MAX_IMPORT_BYTES, PreviewCache

TEXT = "第一章 雨夜\n沈砚推开门。\n第二章 来信\n桌上放着一封信。"


def test_preview_matches_preprocess_and_does_not_expose_path():
    cache = PreviewCache()
    preview = cache.preview(TEXT, "/Users/虚构目录/小说.txt")
    entry = cache.get(preview.preview_id)
    assert entry.source == preprocess(TEXT)
    assert preview.display_name == "小说.txt"
    assert preview.chapter_count == 2 and preview.paragraph_count == 2
    assert preview.char_count == sum(c.char_count() for c in entry.source.chapters)
    assert [c.char_count for c in preview.chapters] == [6, 8]
    assert "/Users" not in preview.model_dump_json()
    entry.source.chapters.clear()
    assert len(cache.get(preview.preview_id).source.chapters) == 2


def test_utf8_bom_and_headingless_inputs_share_preview():
    cache = PreviewCache()
    plain = cache.preview(TEXT)
    bom = cache.preview(("\ufeff" + TEXT).encode("utf-8"))
    assert cache.get(plain.preview_id).source == cache.get(bom.preview_id).source
    single = cache.preview("没有章标题的一段正文。")
    assert single.chapter_count == 1 and single.paragraph_count == 1


@pytest.mark.parametrize("text", ["", " \n\t", "第一章 雨夜\n第二章 来信", b"\xff", "\ud800"])
def test_invalid_text_has_safe_chinese_error(text):
    with pytest.raises(ServiceError) as caught:
        PreviewCache().preview(text)
    assert caught.value.status_code == 422
    assert caught.value.issues[0].where == "text"


def test_byte_limit_and_expiry_are_checked_before_creation():
    now = [0.0]
    cache = PreviewCache(clock=lambda: now[0])
    with pytest.raises(ServiceError) as caught:
        cache.preview("中" * (MAX_IMPORT_BYTES // 3 + 1))
    assert caught.value.status_code == 413
    preview = cache.preview(TEXT)
    now[0] = 599
    assert cache.get(preview.preview_id).text == TEXT
    now[0] = 600
    with pytest.raises(ServiceError) as expired:
        cache.get(preview.preview_id)
    assert expired.value.issues[0].code == "preview_expired"
