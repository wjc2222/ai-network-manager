# AI Network Manager

[简体中文](README.md) · Original 0.2.0 release files · `AI-Network-Manager-0.18.0-Windows-x64.msi` · `AI-Network-Manager-0.18.0-Windows-x64.zip`

Windows app 0.18.0 bundles an independent copy of Mihomo 1.19.33. Quit any older instance. Uninstall the original MSI before installing a rebuilt MSI, or extract the entire ZIP. Then open AI 网络管理. Clash Verge is optional. Bring your own subscription or residential proxy. Web workspaces need Edge or Chrome.

In **Clash 配置**, import a YAML file or an HTTPS subscription. If the provider is directly reachable and there is no local HTTP proxy, select **仅本次直接下载** for this download only. The system resolves the hostname and the provider sees the network's public IP. Proxy failures never trigger direct downloads.

Keep separate profiles and routes for Claude, Gemini, ChatGPT and Google Antigravity. Pick an account, check its public IPv4 address, then launch the appropriate client. The interface is in Simplified Chinese.

![Account cards with sample profiles and routes](docs/images/accounts.png)

## What it manages

- Launch the official Claude, Gemini or ChatGPT site in a dedicated Chrome or Edge profile. ChatGPT also has a standalone Edge window. Compatible Claude Desktop and Antigravity builds can run as native apps. The manager leaves Codex alone.
- Use a Clash subscription node, a residential HTTP/HTTPS/SOCKS5 proxy, or a subscription node as the first hop to a residential proxy. Select a node by name or let the manager try eligible nodes.
- Check the egress IPv4 address with ipify and Amazon over the same local Mihomo proxy. Residential routes require a matching expected IP. A subscription-only session can pin its first matching result. Failed residential routes have no fallback to ordinary subscription egress or a direct business route.
- Track measured latency, verification outcomes and subscription dates. Enter membership and quota reset dates manually.

## Run from source

Use Windows 11 x64, CPython 3.11.9 x64 and PowerShell 7. The preparation script downloads the pinned upstream archive and checks both hashes. For an offline build, pass `--archive` and the path to the [original Mihomo ZIP](THIRD_PARTY_NOTICES.md) to the script.

```powershell
git clone https://github.com/wjc2222/ai-network-manager.git
Set-Location .\ai-network-manager
git switch --detach (Read-Host "Paste the full commit SHA of this historical version")
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r .\windows_build\requirements.lock
.\.venv\Scripts\python.exe -B .\scripts\prepare_core.py
.\.venv\Scripts\python.exe -B main.py
```

Use **Clash 配置** to import a subscription if needed. Under **账号总览**, add an account and select its route. Choose **核验出口** to check the address. Open the desired app from **保护**, sign in directly with the provider and confirm the identity in the actual client. Save work before switching profiles. Choose **停止线路** to stop the route or **完全退出** in the tray to quit.

To run the tests with Node.js installed and build a Windows folder, ZIP and per-user MSI, use these commands in the repository root. Pick a new output directory for each build.

```powershell
.\scripts\check.ps1 -Python .\.venv\Scripts\python.exe
.\build.ps1 -Python .\.venv\Scripts\python.exe -OutputParent .\dist
```

## Scope and disclosure

One route is active at a time. The default mode covers windows launched by the manager and leaves existing tabs, system proxy, DNS, TUN and firewall settings alone. Process sampling can miss short connections. There is no system-wide kill switch. Check external sign-in callbacks, DNS, IPv6 and WebRTC independently.

Windows DPAPI protects the manager's settings for the current Windows user. Application profiles and cookies remain on disk and can be accessible to other processes running as that user. Removing a manager account keeps its login directory.

The optional top-up and relay pages use the local network directly. The relay entry includes a [referral link](https://aileader.work/r/ob4df79btm). Registrations can be attributed to the referrer, who may receive a benefit. No purchase or referral is required to use the manager.

[User guide](docs/guide.md) · [Privacy](docs/privacy.md) · [Security](SECURITY.md) · [Contributing](CONTRIBUTING.md) · [Third-party notices](THIRD_PARTY_NOTICES.md)

Independent community project. Product names belong to their respective owners.
