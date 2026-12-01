"""在测试端检查 PyInstaller 单文件后端的资源和内嵌模块。"""

import json
import plistlib
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path, PurePosixPath

from PyInstaller.archive.readers import CArchiveReader


def check_licenses(archive, modules, root: Path, manifest: dict) -> set[str]:
    components = {row["name"]: row for row in manifest["components"]}
    python_roots = (
        {name.split(".")[0] for name in modules}
        - sys.stdlib_module_names
        - {"novel2storyboard", "_sysconfigdata__darwin_darwin"}
    )
    origins = manifest["pythonRoots"]
    assert python_roots == set(origins), "后端实际模块与许可清单不符"
    assert set(origins.values()) == {
        row["name"] for row in components.values() if row["layer"] == "python"
    }
    locked = {
        row["name"]: row["version"]
        for row in tomllib.loads((root / "uv.lock").read_text(encoding="utf-8"))["package"]
    }
    assert all(
        locked[name] == components[name]["version"] for name in {*origins.values(), "pyinstaller"}
    )
    assert (
        sorted(name for name, row in archive.toc.items() if row[-1] == "b")
        == manifest["backendBinaries"]
    )
    assert components["CPython"]["version"].encode() in archive.extract("libpython3.12.dylib")
    for item in archive.toc:
        if item.endswith(".dist-info/METADATA"):
            package, version = item.split(".dist-info/")[0].rsplit("-", 1)
            assert components[package.replace("_", "-")]["version"] == version, item
    archive_licenses = {
        f"license-notices/{file}": root / "desktop/packaging/licenses" / file
        for component in components.values()
        if component["layer"] in {"python", "cpython", "bootloader"}
        for file in component["files"]
    }
    for name in ("jiter", "pydantic-core"):
        file = f"rust/{name}-crates.txt"
        resource = f"license-notices/{file}"
        assert resource in archive.toc, f"后端缺少 {resource}"
        assert file in components[name]["files"], f"许可清单缺少 {file}"
    assert {name for name in archive.toc if name.startswith("license-notices/")} == set(
        archive_licenses
    )
    for name, path in archive_licenses.items():
        assert archive.extract(name) == path.read_bytes(), name
    return set(archive_licenses)


def check_framework_links(frameworks: Path, manifest: dict) -> None:
    binaries = [
        file
        for file in frameworks.rglob("*")
        if not file.is_symlink() and file.is_file() and file.stat().st_mode & 0o111
    ]
    assert (
        sorted(file.relative_to(frameworks).as_posix() for file in binaries)
        == manifest["frameworkBinaries"]
    )
    info = frameworks / "Electron Framework.framework/Resources/Info.plist"
    electron = next(row for row in manifest["components"] if row["name"] == "Electron")
    assert plistlib.loads(info.read_bytes())["CFBundleVersion"] == electron["version"]
    names = {file.name for file in binaries}
    with tempfile.TemporaryDirectory() as directory:
        alias = Path(directory) / "image"
        for file in [*binaries, frameworks.parent / "MacOS/镜书"]:
            # otool 会把 Helper 名字里的括号当作静态归档成员语法。
            alias.symlink_to(file.resolve())
            links = subprocess.check_output(["otool", "-L", alias], text=True).splitlines()[1:]
            alias.unlink()
            for line in links:
                target = line.strip().split(" (compatibility version", 1)[0]
                assert (
                    target.startswith(("/usr/lib/", "/System/Library/"))
                    or target.startswith(("@rpath/", "@loader_path/"))
                    and PurePosixPath(target).name in names
                ), (file.name, target)


def check(binary: Path, frameworks: Path) -> None:
    archive = CArchiveReader(binary)
    modules = archive.open_embedded_archive("PYZ.pyz").toc.keys()
    root = Path(__file__).resolve().parents[3]
    manifest = json.loads((root / "desktop/packaging/licenses/manifest.json").read_bytes())
    license_files = check_licenses(archive, modules, root, manifest)
    check_framework_links(frameworks, manifest)
    required = {
        "novel2storyboard.pipeline.runner",
        "novel2storyboard.pipeline.nodes.n1_understand",
        "novel2storyboard.pipeline.nodes.n2_bible",
        "novel2storyboard.pipeline.nodes.n3_plan",
        "novel2storyboard.pipeline.nodes.n4_script",
        "novel2storyboard.pipeline.nodes.n5_storyboard",
        "novel2storyboard.schema",
        "novel2storyboard.server.jobs",
        "novel2storyboard.server.export_prepare",
        "novel2storyboard.server.report_parser",
        "novel2storyboard.server.routes_dashboard",
        "novel2storyboard.server.dashboard_evaluation",
        "novel2storyboard.server.dashboard_service",
        "novel2storyboard.server.dashboard_stats",
        "novel2storyboard.observations.reader",
        "zoneinfo",
        "xlsxwriter",
        "markdown_it",
        "mdurl",
        "openai",
        "openai.resources.chat.completions.completions",
        "httpx2",
        "httpcore2",
        "truststore",
        "opentelemetry.context.contextvars_context",
    }
    assert not (missing := required - modules), f"后端缺少必要模块：{sorted(missing)}"
    forbidden = (
        "novel2storyboard.eval",
        "novel2storyboard.pipeline.cli",
        "streamlit",
        "pytest",
        "_pytest",
        "tests",
        "dotenv",
        # 已从项目锁文件删除，不能因开发机仍安装它们而被可选导入带回。
        "certifi",
        "charset_normalizer",
        "itsdangerous",
        "multipart",
        "python_multipart",
        "requests",
        "urllib3",
    )
    for module in modules:
        assert not any(module == name or module.startswith(name + ".") for name in forbidden), (
            module
        )

    prompts = {f"novel2storyboard/prompts/n{i}.md" for i in range(1, 6)}
    project_data = {name for name in archive.toc if name.startswith("novel2storyboard/")}
    assert project_data == prompts, "项目数据只应包含五份流水线提示词"
    source = root / "src"
    for name in prompts:
        assert archive.extract(name) == (source / name).read_bytes(), name
    entry_points = next(
        name
        for name in archive.toc
        if name.startswith("opentelemetry_api-") and name.endswith(".dist-info/entry_points.txt")
    )
    assert b"contextvars_context" in archive.extract(entry_points)
    private = {
        "n2s.toml",
        "runs",
        "evalruns",
        "secrets",
        ".venv",
        ".venv-linux",
        "tests",
        "docs",
        "calls",
        "observations",
        "calibration-materials.md",
        "dashboard-manifest.json",
        "dashboard-summary-audit.md",
        "test-results",
    }
    for name in archive.toc:
        parts = PurePosixPath(name).parts
        assert not private.intersection(parts), name
        assert not any(part.startswith("dashboard-evidence-") for part in parts), name
        if PurePosixPath(name).suffix in {".json", ".jsonl", ".txt", ".md"}:
            assert (
                name in prompts
                or name in license_files
                or any(part.endswith(".dist-info") for part in parts)
            ), name
        assert not any(part == ".env" or part.startswith(".env.") for part in parts), name


if __name__ == "__main__":
    check(Path(sys.argv[1]), Path(sys.argv[2]))
