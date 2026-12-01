import json
from pathlib import Path

import pytest
from pydantic import BaseModel

from novel2storyboard.eval.evalset import (
    EvalsetError,
    clone_for_sample,
    freeze_run,
    load_samples,
)
from novel2storyboard.pipeline.store import RunStore


class Doc(BaseModel):
    text: str


def _call(version: int | None) -> dict:
    return {"kind": "call", "prompt_version": version, "cost": 0.1}


@pytest.fixture
def run_dir(tmp_path: Path) -> RunStore:
    """一个最小的运行目录：两个产物、状态文件，以及 n4/E01 的两次生成记录。"""
    store = RunStore(tmp_path / "src")
    store.write("source", Doc(text="原文"), input_fingerprint="a")
    store.write("n4/E01", Doc(text="剧本"), input_fingerprint="b")
    store.write("n5/E01", Doc(text="分镜"), input_fingerprint="c")
    # 第一次生成：版本 1，一次重试后版本 2；第二次生成（最近一次）：版本 3
    for record in (_call(1), _call(2), {"kind": "summary"}, _call(3), {"kind": "summary"}):
        store.record_call("n4/E01", record)
    # n5 只有一次生成，且没有 Prompt 版本
    store.record_call("n5/E01", _call(None))
    store.record_call("n5/E01", {"kind": "summary"})
    return store


def test_freeze_copies_artifacts_without_calls(run_dir, tmp_path):
    dest = tmp_path / "evalsets" / "aq" / "run"
    freeze_run(run_dir.root, dest)
    assert (dest / "n4" / "E01.json").read_text(encoding="utf-8") == run_dir.read_text("n4/E01")
    assert (dest / "state.json").is_file()
    assert not (dest / "calls").exists()


def test_freeze_writes_prompt_versions(run_dir, tmp_path):
    dest = tmp_path / "run"
    freeze_run(run_dir.root, dest)
    versions = json.loads((dest / "prompt_versions.json").read_text(encoding="utf-8"))
    assert versions == {"n4/E01": 3, "n5/E01": None}


def test_freeze_refuses_to_overwrite(run_dir, tmp_path):
    dest = tmp_path / "run"
    dest.mkdir()
    (dest / "keep.txt").write_text("旧内容", encoding="utf-8")
    with pytest.raises(EvalsetError, match="已经存在"):
        freeze_run(run_dir.root, dest)
    assert (dest / "keep.txt").read_text(encoding="utf-8") == "旧内容"


def test_load_samples_reads_keys_and_tags(tmp_path):
    (tmp_path / "samples.toml").write_text(
        '[[samples]]\nkey = "n4/E02"\ntags = ["对白少", "高潮"]\n\n[[samples]]\nkey = "n1/ch01"\n'
        "tags = []\n",
        encoding="utf-8",
    )
    samples = load_samples(tmp_path)
    assert [(s.key, s.tags) for s in samples] == [("n4/E02", ["对白少", "高潮"]), ("n1/ch01", [])]


def test_load_samples_reports_missing_file(tmp_path):
    with pytest.raises(EvalsetError, match="samples.toml"):
        load_samples(tmp_path)


def test_freeze_stops_on_corrupt_call_record_without_leaving_copy(run_dir, tmp_path):
    bad = next((run_dir.root / "calls").glob("n4__E01.*.json"))
    bad.write_text("{不是 JSON", encoding="utf-8")
    dest = tmp_path / "run"
    with pytest.raises(EvalsetError, match="损坏的调用记录"):
        freeze_run(run_dir.root, dest)
    assert not dest.exists()


def test_freeze_rejects_dir_without_state(tmp_path):
    (tmp_path / "src").mkdir()
    with pytest.raises(EvalsetError, match="state.json"):
        freeze_run(tmp_path / "src", tmp_path / "run")


def test_freeze_versions_fall_back_without_summary(tmp_path):
    """中途失败、没有 summary 的生成，退而用现有的 call；summary 之后未结束的 call 不算。"""
    store = RunStore(tmp_path / "src")
    store.write("n4/E01", Doc(text="剧本"), input_fingerprint="b")
    store.write("n5/E01", Doc(text="分镜"), input_fingerprint="c")
    store.record_call("n4/E01", _call(7))
    for record in (_call(1), {"kind": "summary"}, _call(2)):
        store.record_call("n5/E01", record)
    freeze_run(store.root, tmp_path / "run")
    versions = json.loads((tmp_path / "run" / "prompt_versions.json").read_text(encoding="utf-8"))
    assert versions == {"n4/E01": 7, "n5/E01": 1}


def test_clone_refuses_existing_dest(run_dir, tmp_path):
    evalset = tmp_path / "evalset"
    freeze_run(run_dir.root, evalset / "run")
    (tmp_path / "work").mkdir()
    with pytest.raises(EvalsetError, match="已经存在"):
        clone_for_sample(evalset, tmp_path / "work")


def test_clone_is_independent_of_frozen_copy(run_dir, tmp_path):
    evalset = tmp_path / "evalset"
    freeze_run(run_dir.root, evalset / "run")
    clone = clone_for_sample(evalset, tmp_path / "work")
    before = (evalset / "run" / "n4" / "E01.json").read_text(encoding="utf-8")
    clone.path("n4/E01").write_text("被改过", encoding="utf-8")
    assert (evalset / "run" / "n4" / "E01.json").read_text(encoding="utf-8") == before
    assert clone.read_text("n4/E01") == "被改过"


def test_cli_freeze_writes_under_evalsets(run_dir, tmp_path, monkeypatch):
    from novel2storyboard.pipeline.cli import main

    monkeypatch.chdir(tmp_path)
    lines: list[str] = []
    code = main(["eval", "freeze", "--run", str(run_dir.root), "--name", "aq"], out=lines.append)
    assert code == 0
    assert (tmp_path / "evalsets" / "aq" / "run" / "state.json").is_file()
    assert (
        main(["eval", "freeze", "--run", str(run_dir.root), "--name", "aq"], out=lines.append) == 1
    )
    assert "已经存在" in lines[-1]
