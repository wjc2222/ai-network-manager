# AI 网络管理

**给每个 AI 账号分配独立的工作区和网络线路，启动前先核对实际出口。**

下列链接提供当前发布包，以包内许可为准。要获取本次历史提交的源码，请按下文的提交号检出。

[Windows 安装包](https://github.com/wjc2222/ai-network-manager/releases/download/0.1.0/AI-Network-Manager-0.1.0-Windows-x64.msi) · [免安装 ZIP](https://github.com/wjc2222/ai-network-manager/releases/download/0.1.0/AI-Network-Manager-0.1.0-Windows-x64.zip) · [对应源码](https://github.com/wjc2222/ai-network-manager/releases/download/0.1.0/AI-Network-Manager-0.1.0-source.zip) · [SHA-256 校验](https://github.com/wjc2222/ai-network-manager/releases/download/0.1.0/SHA256SUMS-0.1.0.txt) · [English](README.en.md)

**[Windows 0.1.0](https://github.com/wjc2222/ai-network-manager/releases/tag/0.1.0)** 沿用原系列的账号与网络配置。安装过旧系列 MSI 的用户请先从托盘退出，在 Windows「设置 → 应用 → 已安装的应用」中卸载旧版，再运行新安装包。卸载保留用户资料。也可直接将免安装版完整解压至新目录。

应用已内置 Mihomo 1.19.33，无需安装 Clash Verge。请自行准备订阅或家宽代理。网页入口需要 Chrome 或 Edge。

[快速开始](#快速开始) · [使用指南](docs/guide.md) · [隐私与联网范围](docs/privacy.md) · [参与开发](CONTRIBUTING.md) · [更新记录](CHANGELOG.md)

![概览与三个应用入口](claude_net/guide_images/overview.png)

你可以让一个账号使用 Clash 订阅，另一个账号通过订阅节点连接固定家宽代理。切换时管理器先关闭上一组受管窗口，再按新账号的配置核验出口。日常浏览器和本机 Codex 保持原有设置。上图及下方截图均使用演示数据。

## 六个模块

| 进入 | 可以完成的操作 |
| --- | --- |
| 概览 | 验证与停止线路，启动受管应用，查看运行窗口、实时流量、额度和到期时间 |
| 账号管理 | 搜索与切换账号，管理标签、备注、头像，核验出口，复制线路到新账号 |
| 网络配置 | 在「我的线路」看连接顺序，选择订阅节点或家宽。规则、连接、预览和日志在「高级设置」 |
| 环境检测 | 在「检测结果」查看证据并记录实测项，在「网站检测」打开内嵌检测站 |
| AI 代充与中转站 | 通过本机直连访问可选的第三方服务，跨站链接先确认域名 |
| 使用教程 | 搜索 12 篇离线教程，点击实机截图查看原图，按需跳到对应页面 |

## 支持哪些应用

| 服务 | 受管入口 |
| --- | --- |
| Claude | Chrome、Edge 网页和通过兼容性检查的 Claude Desktop |
| Gemini | Chrome、Edge 网页，另可启动 Google Antigravity 桌面端 |
| ChatGPT | Chrome、Edge 网页，保留 Edge 应用模式 |

管理器只创建本地账号档案。请在相应网站或客户端内登录，并在「登录核对」中确认身份。管理器不会代登、读取 AI 账号密码或自动核对网页身份。不接管 Codex。ChatGPT Desktop 尚未验证独立启动与代理隔离，当前入口禁用。兼容的 Claude Desktop 和 Antigravity 可复用原安装。

## 选择线路

| 使用场景 | 连接顺序 | 如何核对出口 |
| --- | --- | --- |
| 只有订阅 | 受管应用 → 订阅节点 | 可填固定 IPv4，留空时锁定本次连接首次核验一致的 IPv4 |
| 家宽无需前置 | 受管应用 → 家宽代理 | 必须与填写的固定出口 IPv4 一致 |
| 家宽需要前置 | 受管应用 → 订阅节点 → 家宽代理 | 手动选前置或自动尝试，仍须匹配家宽出口 |

- **订阅节点**　支持从本机 Clash Verge、YAML 文件或 HTTPS 链接导入。自动扫描已缓存的 Clash Verge 订阅，以到期日、用量区分同名订阅。保留原名与顺序，支持测延时、筛选和收藏。选择不兼容节点时提示原因。
- **出口核验**　通过专用 Mihomo 端口分别向 ipify 和 Amazon 发起 HTTPS 请求，比较两次结果和预期值。家宽不可用时不自动退回普通订阅或直连。
- **账号管理**　每个账号按应用入口分开存放资料。支持标签分组、到期提醒和线路趋势。用量重置与会员到期由用户记录，不会自动读取官网账单。
- **环境检测**　查看受管进程和连接，检查出口与解析，按需进行测速或打开内嵌检测站。未验证的项目保留原状态。

![Clash 订阅与节点选择](claude_net/guide_images/nodes.png)

## 快速开始

在 Windows 11 x64 上，先退出旧版。使用重新构建的 MSI 时，请先卸载原版 MSI，再运行新安装包。安装程序会在当前用户的桌面和开始菜单添加「AI 网络管理」。使用免安装版时，将 ZIP 完整解压到新的本地目录，运行 `AI网络管理.exe`。两种方式都保留当前 Windows 用户的原有账号档案。可在「设置 → 运行偏好」创建桌面快捷方式，便携版入口带「便携版」后缀，手动创建时遇到同名文件不会覆盖。托盘图标的绿勾表示出口已验证，黄钟表示正在验证或停止，红色感叹号表示异常。

1. 在「概览」点「开始配置」，已有账号时在「账号管理」点「添加账号」。输入本机名称，选默认入口和线路。
2. 在向导中导入 YAML、HTTPS 订阅链接或 Clash Verge 订阅，按需选择前置节点。免前置家宽可跳过订阅。使用家宽时填写已知出口，或点击「检测出口」并确认两站一致的实测结果。接入地址可能与出口不同。
3. 核对后选「仅保存」或「保存并验证后打开」。也可在概览切换入口，点「打开」。使用官方登录页完成登录，再在「登录核对」中确认身份。
4. 使用完毕选择「停止线路」或从托盘「完全退出」。在线时点击窗口关闭按钮可能只是收起到托盘。

![账号管理与独立线路](claude_net/guide_images/accounts.png)

## 边界与隐私

**同一时间只运行一套受管线路。** 默认保护范围限于管理器启动的窗口。管理器使用独立的本机回环端口，不改写宿主 Clash 配置、系统代理、DNS、TUN 或防火墙。专用内核的拒绝规则和进程连接采样无法提供系统级断网保护。短连接、外部登录回调、辅助进程以及实际 DNS、IPv6、WebRTC 路径需要分别核实。

配置库用当前 Windows 用户的 DPAPI 加密。浏览器资料、Cookie 和客户端文件仍由对应程序保管。同一 Windows 用户下的其他进程可能访问这些文件。请勿分享完整资料目录。

> **第三方直连与推荐说明**　「AI充值与中转站」是可选入口，使用本机网络直连。官渠中转包含[固定邀请链接](https://aileader.work/r/ob4df79btm)，网站可关联注册来源，推荐方可能获益。使用账号管理和线路功能不需要通过该入口注册或购买。详见[数据流与触发条件](docs/privacy.md)。

## 构建与贡献

源码运行和构建使用 Windows x64、CPython 3.11.9 x64 和 PowerShell 7。测试还需要 Node.js。在 PowerShell 7 中执行下列命令。已有本地源码时，直接在其根目录从创建虚拟环境开始。

```powershell
git clone https://github.com/wjc2222/ai-network-manager.git
Set-Location .\ai-network-manager
git switch --detach (Read-Host "请粘贴本历史版本的完整提交号")
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r .\windows_build\requirements.lock
.\.venv\Scripts\python.exe -B .\scripts\prepare_core.py
.\.venv\Scripts\python.exe -B main.py
```

准备脚本会从上游下载并校验锁定版本。离线时给脚本传入 `--archive` 和[原始发布 ZIP](THIRD_PARTY_NOTICES.md#随包的-mihomo) 的路径。内核不提交到 Git。仅源码运行且未准备内核时，可使用系统默认安装目录下的稳定版 Verge 内核。构建要求项目内核通过校验，输出完整目录、免安装 ZIP 和当前用户 MSI。再次构建时指定新的输出目录。

```powershell
.\scripts\check.ps1 -Python .\.venv\Scripts\python.exe
.\build.ps1 -Python .\.venv\Scripts\python.exe -OutputParent .\dist
```

欢迎提交兼容性反馈和改进建议。请先阅读[贡献指南](CONTRIBUTING.md)，涉及凭据、登录资料或隔离缺陷时请按[安全策略](SECURITY.md)私下反馈。

项目原创代码以 [MIT](LICENSE) 开源。第三方组件及标识归各自权利人所有，详见[第三方声明](THIRD_PARTY_NOTICES.md)。这是独立项目，与所列服务商无隶属关系。
