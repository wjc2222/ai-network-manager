# AI 网络管理

**给每个 AI 账号分配独立的工作区和网络线路，启动前先核对实际出口。**

开源版 0.1.0 · Windows 应用 0.17.0 · Python 3.11 · PySide6 · [MIT](LICENSE) · [English](README.en.md)

[快速开始](#快速开始) · [使用指南](docs/guide.md) · [隐私与联网范围](docs/privacy.md) · [参与开发](CONTRIBUTING.md) · [更新记录](CHANGELOG.md)

![账号总览，展示独立线路、账号标签、用量重置和会员到期时间](docs/images/accounts.png)

你可以让一个账号使用 Clash 订阅，另一个账号通过订阅节点连接固定家宽代理。切换时管理器先关闭上一组受管窗口，再按新账号的配置核验出口。日常浏览器和本机 Codex 保持原有设置。上图及下方截图均使用演示数据。

## 支持哪些应用

| 服务 | 受管入口 |
| --- | --- |
| Claude | Chrome、Edge 网页和通过兼容性检查的 Claude Desktop |
| Gemini | Chrome、Edge 网页，另可启动 Google Antigravity 桌面端 |
| ChatGPT | Chrome、Edge 网页和独立的桌面网页窗口 |

管理器只创建本地账号档案。请在相应网站或客户端内登录，并在「登录核对」中确认身份。管理器不会代登、读取 AI 账号密码或自动核对网页身份。ChatGPT 桌面网页窗口不调用 ChatGPT 原生客户端或 Codex。

## 选择线路

| 使用场景 | 连接顺序 | 如何核对出口 |
| --- | --- | --- |
| 只有订阅 | 受管应用 → 订阅节点 | 可填固定 IPv4，留空时锁定本次连接首次核验一致的 IPv4 |
| 家宽无需前置 | 受管应用 → 家宽代理 | 必须与填写的固定出口 IPv4 一致 |
| 家宽需要前置 | 受管应用 → 订阅节点 → 家宽代理 | 手动选前置或自动尝试，仍须匹配家宽出口 |

- **订阅节点**　支持从本机 Clash Verge、YAML 文件或 HTTPS 链接导入。按原名搜索、筛选协议、测试单个节点，查看跳过原因和服务商提供的流量信息。
- **出口核验**　通过专用 Mihomo 端口分别向 ipify 和 Amazon 发起 HTTPS 请求，比较两次结果和预期值。家宽不可用时不自动退回普通订阅或直连。
- **账号管理**　每个账号按应用入口分开存放资料。支持标签分组、到期提醒和线路趋势。用量重置与会员到期由用户记录，不会自动读取官网账单。
- **环境检测**　查看受管进程和连接，检查出口与解析，按需进行测速或打开内嵌检测站。未验证的项目保留原状态。

![Clash 订阅与节点选择](docs/images/nodes.png)

## 快速开始

准备 Windows 11 x64、CPython 3.11.9 x64 和 PowerShell 7。使用受管线路还需单独安装 Clash Verge 或 Clash Verge Rev，稳定版内核 `verge-mihomo.exe` 应在系统 `Program Files` 下的对应安装目录。网页入口需要 Chrome 或 Edge。

在 PowerShell 7 中执行以下命令。

```powershell
git clone https://github.com/wjc2222/ai-network-manager.git
Set-Location .\ai-network-manager
git switch --detach (Read-Host "请粘贴本历史版本的完整提交号")
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r .\windows_build\requirements.lock
.\.venv\Scripts\python.exe -B main.py
```

也可以从本次提交的代码页下载源码 ZIP，解压进入项目目录后从创建虚拟环境那一行开始。

1. 第一条线路需要订阅时，在「网络工具 → Clash 配置」中导入。家宽免前置可跳过这步。
2. 在「账号总览」添加账号，选择默认应用及线路。需要家宽时填写代理协议、接入资料和服务商确认的固定出口 IPv4。代理地址和公网出口可能不同。
3. 点击「核验出口」核对结果，再到「保护」打开对应工作区。切换账号或停止前先保存工作。
4. 使用完毕选择「停止线路」或从托盘「完全退出」。在线时点击窗口关闭按钮可能只是收起到托盘。

![保护页面与受管应用入口](docs/images/protection.png)

## 边界与隐私

**同一时间只运行一套受管线路。** 默认保护范围限于管理器启动的窗口。管理器使用独立的本机回环端口，不改写宿主 Clash 配置、系统代理、DNS、TUN 或防火墙。专用内核的拒绝规则和进程连接采样无法提供系统级断网保护。短连接、外部登录回调、辅助进程以及实际 DNS、IPv6、WebRTC 路径需要分别核实。

配置库用当前 Windows 用户的 DPAPI 加密。浏览器资料、Cookie 和客户端文件仍由对应程序保管。同一 Windows 用户下的其他进程可能访问这些文件。请勿分享完整资料目录。

> **第三方直连与推荐说明**　「AI充值与中转站」是可选入口，使用本机网络直连。官渠中转包含[固定邀请链接](https://aileader.work/r/ob4df79btm)，网站可关联注册来源，推荐方可能获益。使用账号管理和线路功能不需要通过该入口注册或购买。详见[数据流与触发条件](docs/privacy.md)。

## 构建与贡献

运行测试还需要 Node.js。构建输出为完整的 Windows 目录及 ZIP，请保留 `_internal`、许可文件和停止脚本。再次构建时指定新的输出目录。

```powershell
.\scripts\check.ps1 -Python .\.venv\Scripts\python.exe
.\build.ps1 -Python .\.venv\Scripts\python.exe -OutputParent .\dist
```

欢迎提交兼容性反馈和改进建议。请先阅读[贡献指南](CONTRIBUTING.md)，涉及凭据、登录资料或隔离缺陷时请按[安全策略](SECURITY.md)私下反馈。

项目原创代码以 [MIT](LICENSE) 开源。第三方组件及标识归各自权利人所有，详见[第三方声明](THIRD_PARTY_NOTICES.md)。这是独立项目，与所列服务商无隶属关系。
