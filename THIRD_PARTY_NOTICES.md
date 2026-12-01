# 镜书第三方许可告知

首发候选的 macOS arm64 安装镜像中的应用在 `镜书.app/Contents/Resources/THIRD_PARTY_NOTICES.md` 附本告知。下表所列文本在源码的 `desktop/packaging/licenses/`，安装后在同一 `Resources/licenses/`。后端自己的 Python 许可也随单文件执行体收在 CArchive 的 `license-notices/` 下。许可原文保留上游版权与原有声明。镜书源码的 MIT 适用于项目自身。

版本和文本清单见 [随包清单](desktop/packaging/licenses/manifest.json)。该链接供源码读者使用。包内对应文件为 `Resources/licenses/manifest.json`，包含版本、上游地址和 SHA256。下表的路径均相对于许可目录。

## Python 运行时与后端内嵌包

| 组件 | 确切版本或提交 | 许可证 | 上游 | 许可文本 |
|---|---|---|---|---|
| annotated-doc | 0.0.7 | MIT | [上游](https://pypi.org/project/annotated-doc/0.0.7/) | `python/annotated-doc/LICENSE` |
| annotated-types | 0.8.0 | MIT | [上游](https://pypi.org/project/annotated-types/0.8.0/) | `python/annotated-types/LICENSE` |
| anyio | 4.16.0 | MIT | [上游](https://pypi.org/project/anyio/4.16.0/) | `python/anyio/LICENSE` |
| click | 8.5.1 | BSD-3-Clause | [上游](https://pypi.org/project/click/8.5.1/) | `python/click/LICENSE.txt` |
| fastapi | 0.165.0 | MIT | [上游](https://pypi.org/project/fastapi/0.165.0/) | `python/fastapi/LICENSE` |
| h11 | 0.16.0 | MIT | [上游](https://pypi.org/project/h11/0.16.0/) | `python/h11/LICENSE.txt` |
| httpcore2 | 2.16.2 | BSD-3-Clause | [上游](https://pypi.org/project/httpcore2/2.16.2/) | `python/httpcore2/LICENSE.md` |
| httpx2 | 2.16.2 | BSD-3-Clause | [上游](https://pypi.org/project/httpx2/2.16.2/) | `python/httpx2/LICENSE.md` |
| idna | 3.20 | BSD-3-Clause | [上游](https://pypi.org/project/idna/3.20/) | `python/idna/LICENSE.md` |
| jiter | 0.19.0 | MIT | [上游](https://pypi.org/project/jiter/0.19.0/) | `python/jiter/LICENSE`、`rust/jiter-crates.txt` |
| markdown-it-py | 4.3.0 | MIT | [上游](https://pypi.org/project/markdown-it-py/4.3.0/) | `markdown-it-py-4.3.0-LICENSE`、`python/markdown-it-py/LICENSE.markdown-it` |
| mdurl | 0.1.2 | MIT | [上游](https://pypi.org/project/mdurl/0.1.2/) | `mdurl-0.1.2-LICENSE` |
| openai | 3.51.0 | Apache-2.0 | [上游](https://pypi.org/project/openai/3.51.0/) | `python/openai/LICENSE`、`python/openai/httpx-aiohttp-LICENSE` |
| opentelemetry-api | 1.45.2 | Apache-2.0 | [上游](https://pypi.org/project/opentelemetry-api/1.45.2/) | `python/opentelemetry-api/LICENSE` |
| pydantic | 2.14.3 | MIT | [上游](https://pypi.org/project/pydantic/2.14.3/) | `python/pydantic/LICENSE` |
| pydantic-core | 2.50.4 | MIT | [上游](https://pypi.org/project/pydantic-core/2.50.4/) | `python/pydantic-core/LICENSE`、`rust/pydantic-core-crates.txt` |
| pygments | 2.21.0 | BSD-2-Clause | [上游](https://pypi.org/project/pygments/2.21.0/) | `python/pygments/AUTHORS`、`python/pygments/LICENSE` |
| sniffio | 1.3.1 | MIT OR Apache-2.0 | [上游](https://pypi.org/project/sniffio/1.3.1/) | `python/sniffio/LICENSE`、`python/sniffio/LICENSE.APACHE2`、`python/sniffio/LICENSE.MIT` |
| starlette | 1.10.0 | BSD-3-Clause | [上游](https://pypi.org/project/starlette/1.10.0/) | `python/starlette/LICENSE.md` |
| truststore | 0.10.5 | MIT | [上游](https://pypi.org/project/truststore/0.10.5/) | `python/truststore/LICENSE` |
| typing-extensions | 4.16.0 | PSF-2.0 | [上游](https://pypi.org/project/typing-extensions/4.16.0/) | `python/typing-extensions/LICENSE` |
| typing-inspection | 0.4.5 | MIT | [上游](https://pypi.org/project/typing-inspection/0.4.5/) | `python/typing-inspection/LICENSE` |
| uvicorn | 0.54.0 | BSD-3-Clause | [上游](https://pypi.org/project/uvicorn/0.54.0/) | `python/uvicorn/LICENSE.md` |
| xlsxwriter | 3.3.4 | BSD-2-Clause | [上游](https://pypi.org/project/xlsxwriter/3.3.4/) | `XlsxWriter-3.3.4-LICENSE.txt` |

## CPython 与随解释器静态链接的库

| 组件 | 确切版本或提交 | 许可证 | 上游 | 许可文本 |
|---|---|---|---|---|
| CPython | 3.12.15 | PSF-2.0 / Python-2.0 / CNRI-Python 等 | [上游](https://www.python.org/downloads/release/python-31215/) | `cpython/LICENSE.txt` |
| Python Build Standalone | 20261013 | MPL-2.0（构建代码） | [上游](https://github.com/astral-sh/python-build-standalone/tree/20261013) | `cpython/LICENSE.build-standalone` |
| bzip2 | 1.0.8 | bzip2-1.0.6 | [上游](https://astral-sh.github.io/mirror/files/bzip2-1.0.8.tar.gz) | `cpython/LICENSE.bzip2.txt` |
| Expat | 2.9.0 | MIT | [上游](https://github.com/libexpat/libexpat/releases/download/R_2_9_0/expat-2.9.0.tar.xz) | `cpython/LICENSE.expat.txt` |
| libffi | 3.8.0 | MIT | [上游](https://github.com/libffi/libffi/releases/download/v3.8.0/libffi-3.8.0.tar.gz) | `cpython/LICENSE.libffi.txt` |
| liblzma（XZ Utils） | 5.8.4 | 0BSD | [上游](https://github.com/tukaani-project/xz/releases/download/v5.8.4/xz-5.8.4.tar.gz) | `cpython/LICENSE.liblzma.txt` |
| mpdecimal | 4.0.0 | BSD-2-Clause | [上游](https://astral-sh.github.io/mirror/files/mpdecimal-4.0.0.tar.gz) | `cpython/LICENSE.mpdecimal.txt` |
| OpenSSL | 3.5.9 | Apache-2.0 | [上游](https://github.com/openssl/openssl/releases/download/openssl-3.5.9/openssl-3.5.9.tar.gz) | `cpython/LICENSE.openssl-3.txt` |
| SQLite | 3.53.1 | 公有领域 | [上游](https://www.sqlite.org/2026/sqlite-autoconf-3530100.tar.gz) | `cpython/LICENSE.sqlite.txt` |

## PyInstaller 引导组件

| 组件 | 确切版本或提交 | 许可证 | 上游 | 许可文本 |
|---|---|---|---|---|
| pyinstaller | 6.22.3 | GPL-2.0-or-later WITH PyInstaller bootloader exception; 部分 Apache-2.0 | [上游](https://pypi.org/project/pyinstaller/6.22.3/) | `python/pyinstaller/COPYING.txt` |

## 应用 ASAR 的前端运行时

| 组件 | 确切版本或提交 | 许可证 | 上游 | 许可文本 |
|---|---|---|---|---|
| react | 19.3.1 | MIT | [上游](https://registry.npmjs.org/react/-/react-19.3.1.tgz) | `npm/react/LICENSE` |
| react-dom | 19.3.1 | MIT | [上游](https://registry.npmjs.org/react-dom/-/react-dom-19.3.1.tgz) | `npm/react-dom/LICENSE` |
| scheduler | 0.28.0 | MIT | [上游](https://registry.npmjs.org/scheduler/-/scheduler-0.28.0.tgz) | `npm/scheduler/LICENSE` |

## 桌面运行环境

| 组件 | 确切版本或提交 | 许可证 | 上游 | 许可文本 |
|---|---|---|---|---|
| Electron | 45.4.1 | MIT | [上游](https://github.com/electron/electron/releases/tag/v45.4.1) | `electron/LICENSE` |
| Chromium | 156.0.8078.100 | BSD-3-Clause 及上游第三方条款 | [上游](https://github.com/chromium/chromium/tree/156.0.8078.100) | `electron/LICENSE.chromium`、`electron/LICENSES.chromium.html` |
| Node.js | 24.22.3 | MIT 及上游第三方条款 | [上游](https://github.com/nodejs/node/tree/v24.22.3) | `electron/LICENSE.node` |

## Frameworks 内动态库与桌面运行环境内嵌组件

| 组件 | 确切版本或提交 | 许可证 | 上游 | 许可文本 |
|---|---|---|---|---|
| ReactiveObjC | 74ab5baccc6f7202c8ac69a8d1e152c29dc1ea76 | MIT | [上游](https://github.com/ReactiveCocoa/ReactiveObjC/tree/74ab5baccc6f7202c8ac69a8d1e152c29dc1ea76) | `electron/LICENSE.reactiveobjc` |
| Squirrel.Mac | fffea30e4a339a7f7d69a3391314b72548d209bd | MIT | [上游](https://github.com/Squirrel/Squirrel.Mac/tree/fffea30e4a339a7f7d69a3391314b72548d209bd) | `electron/LICENSE.squirrel` |
| Mantle | 2a8e2123a3931038179ee06105c9e6ec336b12ea | MIT | [上游](https://github.com/Mantle/Mantle/tree/2a8e2123a3931038179ee06105c9e6ec336b12ea) | `electron/LICENSE.mantle` |
| FFmpeg | 9db86ce5b5b454dfc96c435f9f0723012980c37f | LGPL-2.1-or-later | 同一 GitHub Release 附对应源码 `ffmpeg-source-9db86ce5.tar.xz`，SHA256 `4bce2b83f7b9cbc5a49acb5420444823111aff3778f1ab385530b9afea48aec2`。 [上游修订](https://chromium.googlesource.com/chromium/third_party/ffmpeg/+/9db86ce5b5b454dfc96c435f9f0723012980c37f) | `electron/LICENSES.chromium.html`，源码包内 `ffmpeg/COPYING.LGPLv2.1` |
| SwiftShader | 1e80438d2b93ef36a7c05f8d2b81233bac0e3d16 | Apache-2.0 | [上游](https://github.com/google/SwiftShader/tree/1e80438d2b93ef36a7c05f8d2b81233bac0e3d16) | `electron/LICENSES.chromium.html` |
| ICU | c670d124c9b6aa92c0b492cf543808300e0e6103 | Unicode-3.0 及原告知 | [上游](https://chromium.googlesource.com/chromium/deps/icu/+/c670d124c9b6aa92c0b492cf543808300e0e6103) | `electron/LICENSES.chromium.html` |
| V8 | 5e51e9c6079c7fa65ca75e7919c81ea50734302e | BSD-3-Clause | [上游](https://chromium.googlesource.com/v8/v8/+/5e51e9c6079c7fa65ca75e7919c81ea50734302e) | `electron/LICENSES.chromium.html` |

## 清单范围与证据

- **Python** 从 `uv tree --locked` 和 `uv.lock` 识别源环境。真实安装包按 PYZ 顶层导入、CArchive 内嵌元数据与原生库核对。24 个 Python 发行进入后端。Pygments 也在归档中，即使它经开发环境引入，仍保留许可证和作者列表。python-dotenv 仅在源码依赖，桌面环境由主进程传入配置，单文件后端显式排除它。ruff、pytest、altgraph、macholib、packaging、setuptools 和 pyinstaller-hooks-contrib 未观察到随包 Python 模块。PyInstaller 引导器及运行引导组件另列。
- **解释器** 安装的构建号为 Python Build Standalone 20261013。检查了 CArchive 中的 `libpython3.12.dylib`、标准库、jiter 与 pydantic-core 原生扩展。用 `nm` 区分解释器内定义的 Expat、OpenSSL、SQLite、bzip2、libffi、liblzma 和 mpdecimal 符号，用同号构建清单确认版本。macOS 提供的 zlib、libedit、ncurses、libpanel 和 Apple 系统库通过 `otool -L` 识别为系统动态链接，制品中没有这些独立库文件。
- **npm** `npm ls --omit=dev --all --json` 与锁文件的生产闭包只有 React、ReactDOM 和 Scheduler。ASAR 只收录编译文件和应用清单，未收录 `node_modules`。TypeScript、Vite、Playwright、electron-builder 和其他开发工具用于构建或测试。Electron 的 npm 条目标记为开发依赖，但其原生运行环境实际进入安装包，按桌面运行环境列出。
- **原生框架** Electron 与 Chromium 的 DEPS 给出 Chromium、Node.js、三组 macOS 框架以及 Chromium 集成组件的源码版本。应用主入口、四个 Helper、Frameworks 下的 dylib、崩溃处理器和 ShipIt 已检查链接路径。Chromium 及其集成组件的许可以 Electron 官方随附的 `LICENSES.chromium.html` 为准，本项目逐字节原样收录。FFmpeg 随包为独立动态库，按下节单独提供对应源码。 [Electron 45.4.1 DEPS](https://github.com/electron/electron/blob/v45.4.1/DEPS) · [Chromium 156.0.8078.100 DEPS](https://github.com/chromium/chromium/blob/156.0.8078.100/DEPS)

## GPL、LGPL 与 MPL

| 条目 | 此制品中适用情况和处理 |
|---|---|
| PyInstaller | GPL 及针对生成应用的明确例外。使用发布版的原引导器，未修改引导器源码。原文及例外已随包保留，检查各实际依赖的独立条款。[PyInstaller 上游许可说明](https://www.pyinstaller.org/en/v6.22.3/license.html) |
| FFmpeg | Chromium `156.0.8078.100` 的 DEPS 固定上表的 FFmpeg 修订。其中 `chromium/config/Chrome/mac/arm64/libavutil/ffversion.h` 写有 `#define FFMPEG_VERSION "git-2026-08-25-e5441fe421"`，与应用内 `libffmpeg.dylib` 自报的版本一致。同一 GitHub Release 随 DMG 附 `ffmpeg-source-9db86ce5.tar.xz`，SHA256 `4bce2b83f7b9cbc5a49acb5420444823111aff3778f1ab385530b9afea48aec2`。源码包含固定修订的完整源码、构建配置及中文说明，LGPL 2.1 全文见 `ffmpeg/COPYING.LGPLv2.1` 和包内 `Resources/licenses/electron/LICENSES.chromium.html` 的 FFmpeg 告知。用户可以自行构建并替换应用副本中的动态库。替换后须运行 `codesign --force --deep --sign - "镜书.app"`，重新封印资源，避免 macOS 把应用判为「已损坏」。首次运行可信副本仍可能需要在「隐私与安全性」中为该应用单独放行。 [Electron 构建配置](https://github.com/electron/electron/blob/v45.4.1/build/args/release.gn) · [FFmpeg 分发说明](https://ffmpeg.org/legal.html) |
| Python Build Standalone | 构建仓库为 MPL-2.0，使用上游构建号 20261013 的未修改发行。已附该构建仓库许可证，并指明可取得上游构建源码和补丁的固定版本。各静态库仍按自身许可证。 |
| Chromium 及其集成组件 | Electron 官方随附的 `LICENSES.chromium.html` 保留上游全部条目与许可原文。 |
| jiter、pydantic-core 的 Rust 依赖 | 两份汇编来自确切 PyPI sdist 内的 Cargo.lock，按依赖上界收录。部分 crate 只经开发依赖引入，其中 `colored 3.1.1` 是 jiter 基准测试用的 MPL-2.0 开发依赖，未编入发行 wheel，汇编保留其许可原文。`r-efi` 的所有收录版本仅用于 UEFI 目标，macOS arm64 不编译。本项目选用上游的 MIT 选项，汇编保留上游三选一许可声明。 |
