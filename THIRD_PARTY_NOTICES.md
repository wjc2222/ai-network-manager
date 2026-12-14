# 第三方组件与许可

[MIT 许可证](LICENSE)适用于本项目的原创内容。第三方组件保留其各自的版权和许可。源码仓库提供构建清单和许可文本，构建时从本机 Python 环境收集依赖。具体版本见 [requirements.lock](windows_build/requirements.lock)。

## Qt 和界面组件

Windows 构建动态加载未经本项目修改的 Qt 6.10.2、PySide6 Essentials、PySide6 Addons 和 Shiboken6。版权归 The Qt Company Ltd. 及相关贡献者所有。构建中使用的这些库采用 [LGPL v3](windows_build/licenses/LGPL-3.0-only.txt)，另附 [GPL v3](windows_build/licenses/GPL-3.0-only.txt)。

- 获取对应版本的 [Qt 源码](https://download.qt.io/archive/qt/6.10/6.10.2/single/qt-everywhere-src-6.10.2.tar.xz)和 [PySide6 与 Shiboken6 源码](https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.10.2-src/pyside-setup-everywhere-src-6.10.2.tar.xz)。
- 第三方声明分为 [Qt 通用组件](windows_build/licenses/Qt-third-party.txt)和 [Qt WebEngine 等组件](windows_build/licenses/Qt-WebEngine-third-party.txt)，后者包含 Chromium 的声明。
- 允许依照相应许可修改、重新链接和替换这些库，以及为调试这些修改而进行逆向工程。在程序退出后备份并替换 `_internal` 中 PySide6 和 shiboken6 的相应文件，保持位数、ABI 和目录结构一致。

## Windows 构建

[打包脚本](packaging_support.py)生成的 `第三方许可说明.txt` 列出构建时的组件版本。`licenses` 目录包含 CPython、PyYAML、psutil、pywin32、PyInstaller 引导程序及其例外声明，并包含 [LibYAML](windows_build/licenses/libyaml-LICENSE.txt)、[OpenSSL](windows_build/licenses/OpenSSL-LICENSE.txt) 和 [zlib](windows_build/licenses/zlib-LICENSE.txt) 等许可文本。Microsoft 运行库适用其自身的再发行条款。分发构建时请保留相关声明和许可，并核对所用版本的源码获取方式及再发行条件。

## 外部软件与服务

Clash Verge、Mihomo、Chrome、Edge、Claude、Antigravity 需按所用功能另行安装。项目不分发它们的程序、订阅、账号或系统字体。各产品名称、图标和商标归其权利人所有，仅用于识别相应服务。本项目独立开发，未获这些厂商背书。第三方网站与推荐入口见[隐私说明](docs/privacy.md)。
