**0.1.0 同时提供 Windows x64 和 Apple 芯片 Mac 版本。** 本次新增 Mac 安装镜像，已安装 Windows 0.1.0 当前构建的用户无需更新。两个平台都内置 Mihomo 1.19.33，无需另装 Clash Verge。

| 系统 | 下载 |
| --- | --- |
| Windows x64 | [安装包 MSI](https://github.com/wjc2222/ai-network-manager/releases/download/0.1.0/AI-Network-Manager-0.1.0-Windows-x64.msi) · [便携版 ZIP](https://github.com/wjc2222/ai-network-manager/releases/download/0.1.0/AI-Network-Manager-0.1.0-Windows-x64.zip) |
| macOS 13 及以上，Apple 芯片 | [安装镜像 DMG](https://github.com/wjc2222/ai-network-manager/releases/download/0.1.0/AI-Network-Manager-0.1.0-macOS-arm64.dmg) |

下载后可对照 [SHA-256 校验清单](https://github.com/wjc2222/ai-network-manager/releases/download/0.1.0/SHA256SUMS-0.1.0.txt) 核验对应文件。

### 安装

- **Windows**　原有 MSI 和 ZIP 保持不变。从旧版 MSI 升级时，先从托盘完全退出，在「已安装的应用」中卸载旧版，用户资料会保留。便携版请解压到新目录，运行 `AI网络管理.exe`。
- **Mac**　将「AI网络管理」拖入 Applications，再从「应用程序」启动。请安装 Chrome 或 Edge 稳定版。此构建采用本地签名，未经 Apple Developer ID 签名或公证。如系统无法验证开发者，核对来源与校验值后请参考 [Apple 的打开说明](https://support.apple.com/zh-cn/guide/mac-help/mh40616/mac)。

### 工作区与线路

- 为 ChatGPT、Claude 和 Gemini 分开保存浏览器工作区、线路、用量重置与会员到期提醒。支持扫描本机 Clash Verge Rev 缓存，导入 YAML 或 HTTPS 订阅。
- 支持订阅、家宽和组合线路，打开受管窗口前通过两个站点核验公网 IPv4。管理器仅覆盖自己启动的工作区，保留系统代理、DNS、TUN 和防火墙设置。未启用系统级断网保护。
- Mac 版使用钥匙串保管配置密钥。暂不支持 Intel Mac 和原生桌面客户端。检测和第三方服务提供网址复制，检测时请在受管窗口中粘贴。Windows 配置不能直接复制到 Mac。

### 源码与许可

本次在 0.1.0 补充 Mac 版，标签更新至包含双平台支持的提交。[Mac 构建源码](https://github.com/wjc2222/ai-network-manager/releases/download/0.1.0/AI-Network-Manager-0.1.0-macOS-source.zip) 对应更新后的 0.1.0 标签。[Windows 构建源码](https://github.com/wjc2222/ai-network-manager/releases/download/0.1.0/AI-Network-Manager-0.1.0-source.zip) 保留原始提交 [8d28d6f](https://github.com/wjc2222/ai-network-manager/tree/8d28d6f012f6d2249c27614df132c3ca13f1fa58)。Mihomo 源码和依赖源码另附。

项目原创内容采用 [MITNC-1.0](https://github.com/wjc2222/ai-network-manager/blob/0.1.0/LICENSE)，版权归 AI Network Manager Contributors。此前按 MIT 许可获得的副本仍可按原条款使用。各组件保留其自身许可。

[Mac 使用说明](https://github.com/wjc2222/ai-network-manager/blob/0.1.0/docs/macos.md) · [图文指南](https://github.com/wjc2222/ai-network-manager/blob/0.1.0/docs/guide.md) · [隐私说明](https://github.com/wjc2222/ai-network-manager/blob/0.1.0/docs/privacy.md) · [组件许可](https://github.com/wjc2222/ai-network-manager/blob/0.1.0/THIRD_PARTY_NOTICES.md)
