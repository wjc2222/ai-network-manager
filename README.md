<h1 align="center">AI 网络管理</h1>

<p align="center"><a href="LICENSE"><img alt="许可 MITNC-1.0" src="https://img.shields.io/badge/License-MITNC--1.0-red.svg"></a></p>

<p align="center"><strong>给每个 AI 账号配好独立工作区和网络线路，打开前先确认出口。</strong></p>

<p align="center">
  <a href="https://github.com/wjc2222/ai-network-manager/releases/download/0.1.0/AI-Network-Manager-0.1.0-macOS-arm64.dmg">Mac DMG · Apple Silicon</a> ·
  <a href="https://github.com/wjc2222/ai-network-manager/releases/download/0.1.0/AI-Network-Manager-0.1.0-Windows-x64.msi">Windows 安装包</a> ·
  <a href="https://github.com/wjc2222/ai-network-manager/releases/download/0.1.0/AI-Network-Manager-0.1.0-Windows-x64.zip">Windows 便携版</a> ·
  <a href="https://github.com/wjc2222/ai-network-manager/releases/download/0.1.0/SHA256SUMS-0.1.0.txt">SHA-256 校验清单</a> ·
  <a href="docs/guide.md">图文指南</a> ·
  <a href="README.en.md">English</a>
</p>

**[0.1.0](https://github.com/wjc2222/ai-network-manager/releases/tag/0.1.0) · macOS arm64 和 Windows x64**　两个平台共用版本号，均内置 Mihomo 1.19.33，无需另装 Clash Verge。

**Mac 用户**　适用于 Apple 芯片和 macOS 13 及以上版本。打开 DMG，将应用拖入「应用程序」，安装 Chrome 或 Edge 后启动。此版本未获 Apple 公证，首次打开与校验方法见 [Mac 使用说明](docs/macos.md)。

在同一台电脑上，你可以给写作用的 Claude 固定家宽出口，让个人 ChatGPT 直接走订阅节点，再为 Gemini 单独保存浏览器资料。下次使用时，选中账号，确认线路，打开工作区。日常浏览器和本机 Codex 继续沿用原来的设置。

![概览中查看账号、线路状态、流量和到期提醒](docs/showcase/overview.png)

*截图来自实际运行的应用。账号和网络数据为演示样例。*

## 每个账号都能单独设置

- **工作区**　按账号和启动入口分开存放登录资料。用标签、备注和搜索区分工作与个人账号。可以把线路复制给新账号，登录目录仍各自独立。
- **网络状态**　在概览查看运行窗口、实际出口、实时流量和线路趋势。切换账号后可先核验，再打开目标应用。同一时间只运行一套受管线路。
- **时间提醒**　分别记录用量重置和会员到期时间，查看订阅剩余天数。用量与会员时间由你填写，管理器不会读取官网账单。

![账号卡展示默认入口、线路和到期时间](docs/showcase/accounts.png)

| 应用 | 网页入口 | 桌面入口（仅 Windows） |
| --- | --- | --- |
| ChatGPT | Chrome、Edge、Edge 应用模式 | 暂未启用原生客户端，避免影响本机 Codex |
| Claude | Chrome、Edge | 通过兼容性检查的 Claude Desktop |
| Gemini | Chrome、Edge | 可另行启动 Google Antigravity |

兼容的桌面应用可复用现有安装。首次使用时，在对应网站或客户端登录，打开个人菜单确认身份，再点「我已核对身份」。管理器不代登，也不会自动读取网页内的登录身份。

## 选一条适合你的线路

| 你手头的网络资源 | 连接顺序 | 如何确认出口 |
| --- | --- | --- |
| 只有 Clash 订阅 | 应用 → 订阅节点 | 可指定 IPv4，留空时锁定本次会话首次双站核验一致的结果 |
| 家宽代理可直接连接 | 应用 → 家宽代理 | 核对固定公网 IPv4 |
| 家宽代理需要前置 | 应用 → 指定或自动选择的订阅节点 → 家宽代理 | 更换前置后仍要与家宽出口一致 |

**家宽只给了入口地址？** 选择服务商提供的协议，填好代理资料，点击「检测出口」。管理器经同一代理端口访问 ipify 和 Amazon。两站返回相同的公网 IPv4 后，你可以确认填入。实测值代表当前出口，长期固定性需要向服务商确认。家宽失败时不会自动退回普通订阅或直连。

<details>
<summary><strong>查看线路、订阅节点与环境检测界面</strong></summary>

在「我的线路」检查每一跳，区分前置节点和最终出口。

![我的线路](docs/showcase/routes.png)

自动扫描本机 Clash Verge 缓存，也支持 YAML 文件和 HTTPS 链接。同名订阅可按到期日和流量区分，数据取决于服务商。按原顺序显示节点、别名及不兼容条目，可能含敏感信息的名称会脱敏。可按名称和协议筛选、收藏，停线后测单个节点、整份订阅或全部订阅的延时。

![订阅与节点列表](docs/showcase/nodes.png)

在「环境检测」查看出口核验、解析和进程连接记录，Windows 可用内嵌检测页，Mac 请复制检测网址到受管浏览器复查。节点延时、整条线路的核验耗时和下载速度各有不同的测量方式。

![环境检测结果](docs/showcase/checks.png)

</details>

## 第一次使用

1. **安装或解压**　Mac 请按上方说明安装。Windows 请运行 MSI，或将 ZIP 完整解压到新目录后运行 `AI网络管理.exe`。如已安装旧系列或同版本的旧 MSI，先从托盘「完全退出」，在 Windows「已安装的应用」卸载旧版，再安装本版。卸载保留用户资料。请勿同时运行两个版本。
2. **创建账号**　在「概览」点「开始配置」，已有账号时点「账号管理 → 添加账号」。填写本地名称，选择入口和线路，按提示导入订阅或填写家宽资料。
3. **核验并打开**　点「保存并验证后打开」，也可仅保存，稍后在账号卡核验出口。需要帮助时，可在应用内搜索离线图文教程。
4. **结束使用**　选择「停止线路」或从托盘「完全退出」。关闭主窗口时，应用可能仍在托盘运行。

### 保护范围

默认只覆盖管理器启动的窗口。专用内核监听本机回环端口，保留原 Clash 配置、系统代理、DNS、TUN 和防火墙设置。应用未启用系统级断网保护。短连接可能漏采，外部登录回调、辅助进程、DNS、IPv6 和 WebRTC 需要分别验证。

Mac 版配置使用 AES-256-GCM 加密，密钥保存在钥匙串。Windows 版使用当前用户的 DPAPI。浏览器资料、Cookie 和客户端文件由各应用保管，同一系统用户下的进程仍可能访问。移除管理器账号会保留登录目录。详见[隐私与联网范围](docs/privacy.md)。

## 从源码运行

macOS 的运行、测试和 DMG 打包步骤见 [Mac 构建说明](docs/macos.md#从源码运行与打包)。

Windows 版使用 Windows x64、CPython 3.11.9 x64 和 PowerShell 7。在项目根目录执行以下命令。如需复现 0.1.0 已发布的 Windows 安装包和便携版，请使用[原 Windows 构建提交 8d28d6f](https://github.com/wjc2222/ai-network-manager/tree/8d28d6f012f6d2249c27614df132c3ca13f1fa58)。

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r .\windows_build\requirements.lock
.\.venv\Scripts\python.exe -B .\scripts\prepare_core.py
.\.venv\Scripts\python.exe -B main.py
```

准备脚本下载并校验指定的 Mihomo 版本。离线准备时可用 `--archive` 指向[原始内核压缩包](THIRD_PARTY_NOTICES.md#随包的-mihomo)。测试还需 Node.js。每次构建请指定新的输出目录。

```powershell
.\scripts\check.ps1 -Python .\.venv\Scripts\python.exe
.\build.ps1 -Python .\.venv\Scripts\python.exe -OutputParent .\dist
```

## 发布新版本

Windows 和 Mac 共用 `claude_net/__init__.py` 中的 `__version__`。发布前同步更新 [发布说明](RELEASE.md)、中英文下载链接和更新记录。将发布说明推送到 `main` 后，[发布工作流](.github/workflows/release.yml) 会分别测试和打包两个平台。两端都通过后，新版本的 MSI、便携 ZIP、DMG、源码和校验清单会出现在同一个 GitHub Release 中。重复运行会保留已发布版本的附件。

## 许可与版权

Copyright (c) 2026 AI Network Manager Contributors

当前源码中的项目原创内容采用 [MIT + NO CLAUDE（MITNC-1.0）](LICENSE) 许可。该许可公开源码，排除向 Anthropic 及第 2 条定义的相关方授权。独立用户可以为自己的用途选择工具。再分发时须保留版权、许可声明和第 2 条限制。完整条件见许可原文。

自 0.1.0 重建版起采用 MITNC-1.0。此前按 MIT 许可获得的旧副本仍可按原条款使用。可对照发布页的 SHA-256 校验文件区分同版本的不同构建。随附组件各自的许可保持不变。各应用名称和标识归相应权利人所有。

[更新记录](CHANGELOG.md) · [贡献指南](CONTRIBUTING.md) · [安全反馈](SECURITY.md) · [组件许可](THIRD_PARTY_NOTICES.md)
