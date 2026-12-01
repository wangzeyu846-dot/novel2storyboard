from pathlib import Path

import pytest

from novel2storyboard.pipeline.nodes.n0_preprocess import SourceError, describe, preprocess

NOVEL = (Path(__file__).parents[2] / "fixtures" / "pipeline" / "novel_3ch.txt").read_text(
    encoding="utf-8"
)


def test_three_chapters_are_split_and_numbered():
    source = preprocess(NOVEL)
    assert [c.chapter for c in source.chapters] == [1, 2, 3]
    assert [c.title for c in source.chapters] == [
        "第一章 雨夜的信",
        "第二章 书房对峙",
        "第三章 旧照片",
    ]
    assert [len(c.paragraphs) for c in source.chapters] == [8, 10, 7]
    assert [p.index for p in source.chapters[1].paragraphs] == list(range(1, 11))
    assert source.chapters[0].paragraphs[0].text == "雨从傍晚下到深夜，顾家老宅的屋檐一直在滴水。"
    assert source.format_version == "0.1"


def test_no_heading_means_one_chapter():
    source = preprocess("第一段。\n\n第二段。\n")
    assert len(source.chapters) == 1
    assert source.chapters[0].title == "第 1 章"
    assert [p.text for p in source.chapters[0].paragraphs] == ["第一段。", "第二段。"]


def test_text_before_first_heading_becomes_its_own_chapter():
    source = preprocess("作者的话：感谢阅读。\n第一章 开始\n正文一。\n")
    assert [(c.chapter, c.title) for c in source.chapters] == [(1, "（开头）"), (2, "第一章 开始")]


def test_prologue_gets_a_normal_chapter_number():
    source = preprocess("楔子\n很多年前。\n第一章\n现在。\n番外 一\n以后。\n")
    assert [(c.chapter, c.title) for c in source.chapters] == [
        (1, "楔子"),
        (2, "第一章"),
        (3, "番外 一"),
    ]


def test_windows_newlines_fullwidth_indent_and_blank_lines():
    source = preprocess("第1章 起\r\n\r\n\r\n　　第一段。  \r\n \t \r\n　　第二段。\r\n")
    chapter = source.chapters[0]
    assert chapter.title == "第1章 起"
    assert [p.text for p in chapter.paragraphs] == ["第一段。", "第二段。"]


@pytest.mark.parametrize("text", ["", "  \n\n 　 \n", "第一章\n第二章\n"])
def test_file_without_body_raises_chinese_error(text):
    with pytest.raises(SourceError, match="正文"):
        preprocess(text)


def test_heading_without_body_is_dropped():
    source = preprocess("第一章 空的\n第二章 有内容\n正文。\n")
    assert [(c.chapter, c.title) for c in source.chapters] == [(1, "第二章 有内容")]


def test_long_line_starting_with_chapter_word_is_not_a_heading():
    line = "第一章的故事要从那年说起，那时候我还不知道后来会发生这么多的事情。"
    assert len(line) > 30
    source = preprocess(f"第一章\n{line}\n")
    assert len(source.chapters) == 1
    assert source.chapters[0].paragraphs[0].text == line


def test_source_index_text_of_and_char_count():
    source = preprocess(NOVEL)
    assert source.source_index() == {1: 8, 2: 10, 3: 7}
    text = source.text_of(2, 4, 5)
    assert text.splitlines()[0].startswith("[4] “这封信，你打算瞒我到什么时候？”")
    assert len(text.splitlines()) == 2
    assert source.char_count(3, 1, 1) == len("天亮的时候雨停了。")
    assert source.chapter(3).title == "第三章 旧照片"


def test_describe_lists_every_chapter():
    summary = describe(preprocess(NOVEL))
    assert "共 3 章" in summary
    assert "第二章 书房对峙" in summary and "10 段" in summary
