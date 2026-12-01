# 镜书 0.1.0 随附的 FFmpeg 对应源码

本源码包对应镜书 0.1.0 macOS arm64 安装包中 Electron v45.4.1 自带的 `libffmpeg.dylib`。同一 GitHub Release 同时提供安装包和本源码包。

## 对应关系

Electron v45.4.1 的 `DEPS` 固定 Chromium `156.0.8078.100`。该版本 Chromium 的 `DEPS` 将 `ffmpeg_revision` 固定为 `9db86ce5b5b454dfc96c435f9f0723012980c37f`。该修订的 `chromium/config/Chrome/mac/arm64/libavutil/ffversion.h` 包含这一行：

```c
#define FFMPEG_VERSION "git-2026-08-25-e5441fe421"
```

候选安装包内动态库的 `av_version_info()` 返回相同字符串，`avcodec_license()` 返回 `LGPL version 2.1 or later`。Electron 的 `release.gn` 启用 `is_component_ffmpeg = true`，其导入的 `all.gn` 指定 `ffmpeg_branding = "Chrome"`；FFmpeg fork 的 `BUILD.gn` 在该设置下生成共享库并在 macOS 使用安装名 `@rpath/libffmpeg.dylib`。

`ffmpeg/` 保留该修订的完整源码，含 Chromium fork 的构建文件、生成配置和许可。原始下载地址和指纹如下。

- 下载地址：[Chromium 官方源码整包](https://chromium.googlesource.com/chromium/third_party/ffmpeg/+archive/9db86ce5b5b454dfc96c435f9f0723012980c37f.tar.gz)
- 原始大小 18,925,343 字节，SHA256 为 `ce1414b1dd8442ed133817d5813ae87cc74f254dfec5ce9568411a26c85154ec`。

LGPL 2.1 全文见 [FFmpeg COPYING.LGPLv2.1](ffmpeg/COPYING.LGPLv2.1)。安装包内也可在 `镜书.app/Contents/Resources/licenses/electron/LICENSES.chromium.html` 查阅 FFmpeg 告知。

## 在 Apple 芯片 Mac 上构建动态库

1. 安装与上游要求一致的 Xcode、macOS SDK 和 Chromium `depot_tools`。按随附的 Electron GN 构建说明，用 `gclient` 把 Electron 固定在 `v45.4.1`，同步该版本 `DEPS` 并运行所需 hooks；可在本机执行构建。示例命令从一个专用的空目录执行：

   ```sh
   gclient config --name "src/electron" --unmanaged https://github.com/electron/electron
   gclient sync --with_branch_heads --with_tags --revision src/electron@refs/tags/v45.4.1
   cd src
   ```

2. 核对 `third_party/ffmpeg` 的修订与随附 `chromium/DEPS` 一致。需要使用本源码包中的文件（含自己的修改）时，先把同步得到的 `third_party/ffmpeg` 备份到构建树外，再用本包的 `ffmpeg/` 替换目录。保留 Electron 的 Release 参数和 Apple 芯片目标。
3. 从同步后的 `src/` 目录生成构建配置，查询并构建共享库目标：

   ```sh
   gn gen out/Release --args='import("//electron/build/args/release.gn") target_cpu = "arm64"'
   gn desc out/Release //third_party/ffmpeg:ffmpeg outputs
   autoninja -C out/Release ffmpeg
   ```

   按 `gn desc` 返回的路径找到 `libffmpeg.dylib`。用 `lipo -archs` 确认包含 `arm64`，用 `otool -D` 核对安装名为 `@rpath/libffmpeg.dylib`。替换用的库须保持 Electron v45.4.1 所用的 ABI 与导出符号。

构建文件见 `electron/build/args/`、`chromium/media/media_options.gni` 和 `ffmpeg/BUILD.gn`。同步时使用 Electron 的 `DEPS`，其中也固定了 Chromium 和 Electron 补丁的来源。构建环境、版本同步与工具安装细节见 [Electron v45.4.1 构建指南](https://github.com/electron/electron/blob/v45.4.1/docs/development/build-instructions-gn.md)。本轮验证了随包版本和源码对应关系，未重编 Electron 或 FFmpeg。

## 替换镜书中的动态库

1. 退出镜书，用 Finder 将 `镜书.app` 复制到自己有写入权限的目录，保留原应用备份。
2. 在副本上选择「显示包内容」，用自己的库替换 `Contents/Frameworks/Electron Framework.framework/Versions/A/Libraries/libffmpeg.dylib`。保留库文件名和所在目录。
3. 替换动态库会破坏原有资源封印。先在「终端」切换到存放应用副本的目录，用以下命令对副本重新做完整的临时签名并验证。跳过重签时，macOS 会报告应用「已损坏」。

   ```sh
   codesign --force --deep --sign - "镜书.app"
   codesign --verify --deep --strict "镜书.app"
   ```

4. 打开应用副本。镜书未做 Developer ID 签名或公证。若 macOS 拦截可信副本，先尝试打开，再到「系统设置 → 隐私与安全性 → 仍要打开」，确认「打开」。该例外只针对这份副本。 [Apple 放行说明](https://support.apple.com/en-us/102445)
