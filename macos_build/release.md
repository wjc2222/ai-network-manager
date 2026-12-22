首个 Mac 版，适用于 **Apple 芯片（M 系列）和 macOS 13 或更高版本**。请安装 Google Chrome 或 Microsoft Edge 稳定版。内置 Mihomo 1.19.33，无需另装 Clash Verge。

### 安装

1. 下载 `AI-Network-Manager-0.2.0-macOS-arm64.dmg`，可对照 `SHA256SUMS-0.2.0.txt` 核验文件。
2. 打开 DMG，把「AI网络管理」拖入 Applications，从「应用程序」启动。
3. 此构建采用本地签名，未经 Apple Developer ID 签名或公证。若 macOS 提示无法验证开发者，请先核对来源和校验值，再参考 [Apple 的打开说明](https://support.apple.com/zh-cn/guide/mac-help/mh40616/mac)。

### 功能与范围

- 支持 ChatGPT、Claude、Gemini 网页工作区和 ChatGPT 的 Edge 应用模式。按账号和入口分开保存登录资料。
- 支持订阅节点、家宽代理及组合线路，可导入本机 Clash Verge Rev 缓存、YAML 或 HTTPS 订阅。启动前双站核验 IPv4。
- 配置使用 AES-256-GCM 加密，密钥由 macOS 钥匙串保存。浏览器资料由浏览器自行管理。Windows 配置不能直接复制到 Mac。
- 暂不支持 Intel Mac 和受管原生桌面客户端。网站检测与第三方服务仅提供网址复制。检测时请在受管窗口里粘贴网址。
- 仅管理由本应用启动的工作区，不调整系统代理、DNS 或防火墙。线路运行时可以驻留菜单栏，按 ⌘Q 完全退出。

[Mac 使用说明](https://github.com/wjc2222/ai-network-manager/blob/0.2.0/docs/macos.md) · [源码与组件许可](https://github.com/wjc2222/ai-network-manager/blob/0.2.0/THIRD_PARTY_NOTICES.md) · [Windows 0.1.0 下载](https://github.com/wjc2222/ai-network-manager/releases/tag/0.1.0)
