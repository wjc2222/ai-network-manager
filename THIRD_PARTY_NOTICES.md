# 第三方组件与许可

[MITNC-1.0 许可证](LICENSE)适用于本项目的原创内容。第三方组件保留其各自的版权和许可。源码仓库提供构建清单和许可文本，构建时从本机 Python 环境收集依赖。具体版本见 [requirements.lock](windows_build/requirements.lock)。

## Qt 和界面组件

Windows 构建动态加载未经本项目修改的 Qt 6.10.2、PySide6 Essentials、PySide6 Addons 和 Shiboken6。版权归 The Qt Company Ltd. 及相关贡献者所有。构建中使用的这些库采用 [LGPL v3](windows_build/licenses/LGPL-3.0-only.txt)，另附 [GPL v3](windows_build/licenses/GPL-3.0-only.txt)。

- 获取对应版本的 [Qt 源码](https://download.qt.io/archive/qt/6.10/6.10.2/single/qt-everywhere-src-6.10.2.tar.xz)和 [PySide6 与 Shiboken6 源码](https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.10.2-src/pyside-setup-everywhere-src-6.10.2.tar.xz)。
- 第三方声明分为 [Qt 通用组件](windows_build/licenses/Qt-third-party.txt)和 [Qt WebEngine 等组件](windows_build/licenses/Qt-WebEngine-third-party.txt)，后者包含 Chromium 的声明。
- 允许依照相应许可修改、重新链接和替换这些库，以及为调试这些修改而进行逆向工程。在程序退出后备份并替换 `_internal` 中 PySide6 和 shiboken6 的相应文件，保持位数、ABI 和目录结构一致。

## macOS 构建

Apple 芯片版使用 [Mac 依赖清单](macos_build/requirements.lock) 中的 Qt 6.10.2、PySide6 Essentials 和 Shiboken6，沿用上文的 Qt 许可与源码链接。动态库位于 `AI网络管理.app/Contents/Frameworks`，替换后需重新签名。此版本不包含 Qt WebEngine。CPython、PyInstaller、psutil、PyYAML、cryptography、cffi、pycparser、certifi 及其他组件的许可和版本清单位于 `Contents/Resources/licenses`。

独立的 [Mihomo 1.19.33 macOS arm64 上游压缩包](https://github.com/MetaCubeX/mihomo/releases/download/v1.19.33/mihomo-darwin-arm64-v1.19.33.gz) SHA-256 为 `060b64b0f2c9a310831db0fe4adb2878de67bfa606c311813c1f13966aa504b6`。解压后原样放入 `Contents/Resources/core/mihomo`，SHA-256 为 `f3e8ae41397c08cbf900ce1f7c8a168285d29954e9bca5d84d69a2b2561adfe9`。下方 Mihomo 的 GPL 许可、依赖声明、对应源码及依赖源码同样适用，构建目标为 `darwin-arm64`。

## Windows 构建

[打包脚本](packaging_support.py)生成的 `第三方许可说明.txt` 列出构建时的组件版本。`licenses` 目录包含 CPython、PyYAML、psutil、pywin32、PyInstaller 引导程序及其例外声明，并包含 [LibYAML](windows_build/licenses/libyaml-LICENSE.txt)、[OpenSSL](windows_build/licenses/OpenSSL-LICENSE.txt) 和 [zlib](windows_build/licenses/zlib-LICENSE.txt) 等许可文本。Microsoft 运行库适用其自身的再发行条款。分发构建时请保留相关声明和许可，并核对所用版本的源码获取方式及再发行条件。

## 随包的 Mihomo

Windows 安装包及免安装 ZIP 含独立运行的 Mihomo 1.19.33。版权归 Mihomo 及其贡献者，保留 [上游 GPL 第 3 版许可](windows_build/licenses/Mihomo-LICENSE.txt) 和 [Go 与依赖组件声明](windows_build/licenses/Mihomo-dependencies.txt)。本项目将文件改名为 `core/mihomo.exe`，未修改程序内容。此组件不适用本项目的 MITNC-1.0 许可。

- [上游发布包](https://github.com/MetaCubeX/mihomo/releases/download/v1.19.33/mihomo-windows-amd64-v2-v1.19.33.zip) 的 SHA-256 为 `e997417c2d50c45c314448e4749c52b912323f493f2580e475af7f9bda3dbf64`。
- 解压后的可执行文件 SHA-256 为 `0b4c7353057a78de8a09db445351aadec7d72a4f48adc7d99691f3c5ff74d3da`。
- [下载本版对应源码](https://github.com/wjc2222/ai-network-manager/releases/download/0.1.0/mihomo-1.19.33-source.zip)，对应 [MetaCubeX/mihomo 提交 3f27ef3](https://github.com/MetaCubeX/mihomo/tree/3f27ef39f8c96bbfbc8b0b9bb10f5c9ef60149d8)。源码包包含依赖清单 `go.mod`、`go.sum` 和构建脚本。Windows 目标是 `windows-amd64-v2`，构建选项见 `Makefile` 和 `.github/workflows/build.yml`。
- [下载该版本的依赖源码与各组件许可](https://github.com/wjc2222/ai-network-manager/releases/download/0.1.0/mihomo-1.19.33-vendor.tar.gz)。这是上游同一版本的 `vendor.tar.gz`，解压至内核源码根目录后得到 `vendor` 目录。

## 外部软件与服务

Clash Verge 仅在读取其已有订阅时可选。Chrome、Edge、Claude、Antigravity 需按所用功能另行安装。项目不分发这些外部应用、订阅、账号或系统字体。各产品名称、图标和商标归其权利人所有，仅用于识别相应服务。本项目独立开发，未获这些厂商背书。第三方网站与推荐入口见[隐私说明](docs/privacy.md)。
