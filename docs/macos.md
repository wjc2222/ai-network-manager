# 在 Mac 上使用 AI 网络管理

0.1.0 支持搭载 Apple 芯片的 Mac，最低系统版本为 macOS 13。菜单栏的苹果菜单 →「关于本机」可查看芯片与系统。须另装 Chrome 或 Microsoft Edge 稳定版，放在系统或个人的「应用程序」目录。

## 安装与启动

1. 从 [0.1.0 发布页](https://github.com/wjc2222/ai-network-manager/releases/tag/0.1.0) 将 Mac DMG 和 `SHA256SUMS-0.1.0.txt` 保存到同一文件夹。校验清单同时列出了 Windows 和 Mac 文件。若下载到默认目录，在终端中运行以下命令，仅校验 Mac 镜像。应显示镜像文件名和 `OK`。

   ```sh
   cd ~/Downloads
   grep 'AI-Network-Manager-0\.1\.0-macOS-arm64\.dmg$' SHA256SUMS-0.1.0.txt | shasum -a 256 -c -
   ```

2. 打开 DMG，将「AI网络管理」拖入 Applications。推出镜像，从「应用程序」打开。更新前先完全退出旧版。
3. 本版仅有本地签名，未通过 Apple Developer ID 签名或公证。遇到开发者验证提示时，确认文件可信、校验匹配后，按 [Apple 的说明](https://support.apple.com/zh-cn/guide/mac-help/mh40616/mac) 在「系统设置 → 隐私与安全性」中处理。无需关闭系统安全保护。
4. 在「设置 → 本机组件」点「检测」，确认浏览器和内置 Mihomo 可用。在概览点「开始配置」，选择网页入口并按[图文指南](guide.md)设置线路。第一次保存或更新应用后，系统可能提示授权本应用访问钥匙串。

## 使用范围

- 支持 Claude、Gemini 和 ChatGPT 的 Chrome 与 Edge 网页工作区，另有 ChatGPT 的 Edge 应用模式。原生桌面客户端暂不可用。需要在每个独立入口中登录。
- 管理器会读取 Clash Verge Rev 已缓存的订阅，也可手动导入 YAML 或 HTTPS 链接。默认远程导入需要系统中启用可用的本机回环 HTTP 代理，也可明确选择仅本次直接下载。
- 在「环境检测 → 网站检测」复制网址，到已经过核验的受管浏览器中粘贴，返回「检测结果」选中对应窗口记录样本。第三方服务也仅提供网址复制。网站看到的出口取决于实际打开它的浏览器。Mac 版不启动 Windows 内嵌网页。
- 线路运行时，关闭主窗口可能会驻留菜单栏。使用菜单栏图标恢复窗口。先保存浏览器中的工作，再按 ⌘Q 或选择「完全退出」。
- 数据在 `~/Library/Application Support/ClaudeNetworkManager/`。配置文件 `state.enc` 使用钥匙串中的密钥加密。删除钥匙串记录会导致已有配置和工作区归属记录无法读取。Windows DPAPI 文件不兼容。移除账号或将应用移到废纸篓后，登录资料仍保留在本机。详见[隐私说明](privacy.md)。

## 从源码运行与打包

在 Apple 芯片 Mac 使用原生 arm64 CPython 3.12、Xcode 命令行工具与支持 `node --test` 的 Node.js。在项目根目录运行以下命令。

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r macos_build/requirements.lock
.venv/bin/python scripts/prepare_core.py
.venv/bin/python main.py
```

离线准备时，可给准备脚本传入 `--archive /path/to/mihomo-darwin-arm64-v1.19.33.gz`。脚本会核对压缩包与可执行文件的 SHA-256。

```sh
.venv/bin/python -B scripts/check_macos.py
node --test tests/test_browser_extension.cjs
.venv/bin/python macos_build/build.py
```

测试使用临时用户目录和模拟的钥匙串。构建脚本生成应用图标、打包 Qt 和内核、验证签名、启动已打包应用并离线检查内核，最后在 `dist/` 输出 DMG 和 SHA-256 清单。不同构建生成的镜像校验值可能不同，应使用同一次构建的配套清单。

发布新版本时，在 `claude_net/__init__.py` 中统一设置版本号，并更新仓库根目录的 `RELEASE.md`。变更进入 `main` 后，GitHub Actions 分别在 Windows 和 macOS 上测试和构建。两边都成功后，Windows MSI、便携 ZIP、Mac DMG 和合并的 SHA-256 校验清单会一起发布到同一个 Release。
