from pathlib import Path

import pytest

from novel2storyboard.pipeline.cli import main
from novel2storyboard.pipeline.llm import FakeLLM
from novel2storyboard.pipeline.store import (
    PLAN_DRAFT,
    SETTINGS,
    SOURCE,
    RunStore,
    Status,
    board_key,
)
from novel2storyboard.schema import ProjectSettings

ROOT = Path(__file__).parents[2]
NOVEL = str(ROOT / "tests" / "fixtures" / "pipeline" / "novel_3ch.txt")
CONFIG = str(ROOT / "n2s.example.toml")


@pytest.fixture
def cli(tmp_path):
    """返回 (执行命令的函数, 输出的行, 运行目录)。"""
    lines: list[str] = []
    run_dir = tmp_path / "work"

    def call(*argv: str, llm=None, answer: str = "y") -> int:
        lines.clear()
        full = [*argv, "--run", str(run_dir), "--config", CONFIG]
        return main(full, llm=llm, out=lines.append, ask=lambda _prompt: answer)

    return call, lines, run_dir


def text(lines: list[str]) -> str:
    return "\n".join(lines)


def test_cli_help_lists_pipeline_and_eval_commands_only(capsys):
    with pytest.raises(SystemExit) as result:
        main(["--help"])
    assert result.value.code == 0
    assert "{new,run,status,approve,rerun,keep,eval}" in capsys.readouterr().out
    with pytest.raises(SystemExit) as result:
        main(["ui"])
    assert result.value.code == 2


def test_cli_new_prints_chapter_summary(cli):
    call, lines, run_dir = cli
    assert call("new", NOVEL, "--aspect", "16:9") == 0
    assert "共 3 章" in text(lines) and "第二章 书房对峙" in text(lines)
    store = RunStore(run_dir)
    assert store.exists(SOURCE)
    assert store.read(SETTINGS, ProjectSettings).aspect_ratio == "16:9"
    assert call("new", NOVEL) == 1 and "已经存在" in text(lines)


def test_cli_new_reports_missing_or_empty_source(cli, tmp_path):
    call, lines, _ = cli
    assert call("new", str(tmp_path / "没有这个文件.txt")) == 1 and "读不了" in text(lines)
    empty = tmp_path / "empty.txt"
    empty.write_text("", encoding="utf-8")
    assert call("new", str(empty)) == 1 and "正文" in text(lines)


def test_cli_commands_before_new_give_chinese_error(cli):
    call, lines, _ = cli
    assert call("status") == 1 and "不存在" in text(lines)


def test_cli_full_flow(cli, full_replies):
    call, lines, run_dir = cli
    llm = FakeLLM(full_replies())
    call("new", NOVEL)
    assert call("run", llm=llm, answer="n") == 0 and llm.calls == []  # 没确认费用就不调用
    assert "最多" in text(lines) and "没有确认费用" in text(lines)

    assert call("run", llm=llm) == 0
    assert "审核点 1" in text(lines) and len(llm.calls) == 5
    assert call("status") == 0
    assert f"[等待审核] {PLAN_DRAFT}" in text(lines) and "累计估算费用" in text(lines)

    assert call("approve", "review1") == 0 and "已确认" in text(lines)
    assert call("run", "--yes", llm=llm) == 0 and len(llm.calls) == 9
    assert call("approve", "E01") == 0
    assert RunStore(run_dir).state(board_key("E01")).status == Status.APPROVED
    assert call("status") == 0 and f"[已确认] {board_key('E01')}" in text(lines)
    assert "9 个镜头" in text(lines)  # 提示也会显示


def test_cli_approve_prints_issues_and_returns_nonzero(cli, full_replies, edit_json):
    call, lines, run_dir = cli
    call("new", NOVEL)
    call("run", "--yes", llm=FakeLLM(full_replies()))
    edit_json(
        RunStore(run_dir),
        PLAN_DRAFT,
        lambda d: d["episodes"][1]["plot_point_ids"].insert(0, "P02-04"),
    )
    assert call("approve", "review1") == 1
    assert "没有通过" in text(lines) and "P02-04" in text(lines)


def test_cli_status_lists_stale_degraded_and_failed(cli, full_replies, edit_json):
    call, lines, run_dir = cli
    replies = full_replies()
    replies["n4"] = ["坏的"] * 3 + replies["n4"][1:]
    replies["n5"] = replies["n5"][1:]
    llm = FakeLLM(replies)
    call("new", NOVEL)
    call("run", "--yes", llm=llm)
    call("approve", "review1")
    call("run", "--yes", llm=llm)
    edit_json(RunStore(run_dir), PLAN_DRAFT, lambda d: d["episodes"][1].update(title="新标题"))
    call("approve", "review1")
    assert call("status") == 0
    output = text(lines)
    assert "n4/E01（降级，需人工处理）" in output
    assert "已过期" in output and "n5/E02" in output
    assert call("keep", "n4/E02") == 0 and "仍然有效" in text(lines)
    assert call("keep", "n2/bible_draft") == 1


def test_cli_rerun_respects_human_edits(cli, full_replies, edit_json, reply_text):
    call, lines, run_dir = cli
    llm = FakeLLM(full_replies())
    call("new", NOVEL)
    call("run", "--yes", llm=llm)
    call("approve", "review1")
    call("run", "--yes", llm=llm)
    edit_json(
        RunStore(run_dir),
        board_key("E01"),
        lambda d: d["episode"]["scenes"][0]["shots"][0].update(keyframe="作者改的"),
    )
    again = FakeLLM({"n5": [reply_text("n5_E01")]})
    assert call("rerun", "n5/E01", llm=again) == 1 and "人工修改" in text(lines)
    assert call("rerun", "n5/E01", "--force", llm=again) == 0 and "已重新生成" in text(lines)


def test_cli_missing_config_gives_chinese_error(cli, tmp_path):
    call, lines, run_dir = cli
    call("new", NOVEL)
    lines.clear()
    code = main(
        ["run", "--run", str(run_dir), "--config", str(tmp_path / "nope.toml")], out=lines.append
    )
    assert code == 1 and "找不到配置文件" in text(lines)
