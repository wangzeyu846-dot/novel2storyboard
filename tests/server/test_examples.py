import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from novel2storyboard.pipeline.gates import review1_is_current
from novel2storyboard.pipeline.store import PLAN, Status, board_key
from novel2storyboard.pipeline.units import Stage2
from novel2storyboard.schema import EpisodeDocument, ShotStatus
from novel2storyboard.server.examples import PUBLIC_CONFIG, ExampleProject

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "desktop/packaging/examples/webnovel"
PREPARE = ROOT / "desktop/scripts/prepare-example.py"
FROZEN = ROOT / "evalsets/webnovel/run"


def _hashes(directory: Path) -> dict[str, str]:
    return {
        path.relative_to(directory).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in directory.rglob("*")
        if path.is_file()
    }


def test_example_reads_current_review1_and_preserves_missing_and_degraded_episodes():
    example = ExampleProject(EXAMPLE)
    assert example.summary.is_example and example.summary.read_only
    assert example.summary.spent_yuan is None
    assert example.summary.cost_source == "unavailable"
    assert example.summary.chapter_count == 6
    assert example.summary.episode_count == 12
    assert example.summary.stage == "review2"
    assert example.parameters.duration_sec == (60, 90)
    assert example.included_episodes == {"E01", "E02", "E03"}
    store = example.store()
    assert review1_is_current(store)
    assert Stage2.load(store).episode_ids()[3:] == example.manifest["omitted_episodes"]
    assert not store.state(board_key("E01")).degraded
    assert store.state(board_key("E03")).degraded
    assert store.state(board_key("E03")).status == Status.AWAITING_REVIEW
    assert not store.is_modified(board_key("E03"))
    assert not store.exists(board_key("E04"))
    assert store.state(board_key("E04")).status == Status.PENDING
    document = store.read(board_key("E03"), EpisodeDocument)
    degraded = [
        shot
        for scene in document.episode.scenes
        for shot in scene.shots
        if shot.status == ShotStatus.NEEDS_HUMAN
    ]
    assert degraded and all(shot.line_ids is None for shot in degraded)
    assert all(not issue.startswith("原文：") for shot in degraded for issue in shot.issues)


def test_example_store_can_preview_state_without_modifying_artifacts():
    original = _hashes(EXAMPLE)
    example = ExampleProject(EXAMPLE)
    store = example.store()
    store.mark_stale(board_key("E01"), "内存预览")
    assert store.state(board_key("E01")).stale_reason == "内存预览"
    assert example.store().state(board_key("E01")).stale_reason is None
    with pytest.raises(PermissionError):
        store.record_call(PLAN, {"cost": 1})
    assert _hashes(EXAMPLE) == original
    assert dict(example.manifest["files"]) == {
        path: digest for path, digest in original.items() if path != "manifest.json"
    }


def test_prepare_example_uses_only_allowed_files_and_redacts_diagnostics(tmp_path):
    source = tmp_path / "runs/webnovel"
    shutil.copytree(FROZEN, source)
    secret = "sk-PLACEHOLDER_NOT_A_REAL_SECRET"
    for name in ("n2s.toml", ".env", "calls/raw.json"):
        path = source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(secret, encoding="utf-8")
    state_path = source / "state.json"
    state = json.loads(state_path.read_bytes())
    state["n4/E01"]["warnings"].append(f"历史诊断含私有文字 {secret}")
    state["n4/E01"]["failure"] = f"/Users/private/{secret}"
    state["n4/E99"] = state["n4/E01"]
    state_path.write_text(json.dumps(state), encoding="utf-8")
    original = _hashes(source)
    output = tmp_path / "example"
    command = [
        sys.executable,
        str(PREPARE),
        "--runs-dir",
        str(source.parent),
        "--source",
        "webnovel",
        "--output",
        str(output),
    ]
    subprocess.run(command, cwd=ROOT, check=True, capture_output=True)
    assert _hashes(source) == original
    assert "calls/raw.json" not in _hashes(output)
    assert ".env" not in _hashes(output)
    assert not (output / "n2s.toml").exists()
    assert (output / PUBLIC_CONFIG).is_file()
    assert secret not in "".join(p.read_text() for p in output.rglob("*") if p.is_file())
    packaged = json.loads((output / "state.json").read_bytes())
    assert "n4/E99" not in packaged
    assert packaged["n4/E01"]["warnings"]
    assert packaged["n4/E01"]["failure"]
    subprocess.run([*command, "--check"], cwd=ROOT, check=True, capture_output=True)


def test_example_rejects_corrupted_or_unlisted_assets(tmp_path):
    directory = tmp_path / "example"
    shutil.copytree(EXAMPLE, directory)
    (directory / "source.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError):
        ExampleProject(directory)
    shutil.copyfile(EXAMPLE / "source.json", directory / "source.json")
    (directory / "private.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError):
        ExampleProject(directory)
