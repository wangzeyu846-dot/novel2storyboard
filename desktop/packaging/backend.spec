"""镜书单文件后端，随流水线收录 N1～N5 的五份提示词。"""

# PyInstaller 执行 spec 时提供 Analysis、PYZ、EXE 和 SPECPATH。
# ruff: noqa: F821

import json
from pathlib import Path

from PyInstaller.utils.hooks import copy_metadata

packaging_dir = Path(SPECPATH)
repository = packaging_dir.parent.parent
prompt_dir = repository / "src/novel2storyboard/prompts"
prompts = [(str(prompt_dir / f"n{i}.md"), "novel2storyboard/prompts") for i in range(1, 6)]
license_dir = packaging_dir / "licenses"
manifest = json.loads((license_dir / "manifest.json").read_text(encoding="utf-8"))
# 单文件执行体也可独立交付，附上它实际包含的 Python 组件告知。
backend_licenses = {
    name
    for component in manifest["components"]
    if component["layer"] in {"python", "cpython", "bootloader"}
    for name in component["files"]
}
license_data = [
    (str(license_dir / name), str(Path("license-notices", name).parent))
    for name in sorted(backend_licenses)
]

analysis = Analysis(
    [str(packaging_dir / "backend-entry.py")],
    pathex=[str(repository / "src")],
    binaries=[],
    # 上下文实现通过 entry points 查找，缺少元数据时会在启动时写错误日志。
    datas=prompts + license_data + copy_metadata("opentelemetry-api"),
    hiddenimports=["opentelemetry.context.contextvars_context"],
    hookspath=[],
    runtime_hooks=[],
    # 桌面使用独立的启动入口和凭据，CLI、评测、旧网页及可选依赖不随包分发。
    excludes=[
        "novel2storyboard.pipeline.cli",
        "novel2storyboard.eval",
        "streamlit",
        "dotenv",
        "pytest",
        "_pytest",
        "setuptools",
        "websockets",
        "numpy",
        "pandas",
        "PIL",
        "pyarrow",
        # 旧网页遗留在开发机上的可选依赖，不在当前锁文件内。HTTPS 走 truststore。
        "certifi",
        "charset_normalizer",
        "itsdangerous",
        "multipart",
        "python_multipart",
        "requests",
        "urllib3",
    ],
    noarchive=False,
)

archive = PYZ(analysis.pure)
executable = EXE(
    archive,
    analysis.scripts,
    analysis.binaries,
    analysis.datas,
    [],
    name="jingshu-server",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    target_arch="arm64",
    codesign_identity=None,
    entitlements_file=None,
)
