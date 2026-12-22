<h1 align="center">AI Network Manager</h1>

<p align="center"><a href="LICENSE"><img alt="License MITNC-1.0" src="https://img.shields.io/badge/License-MITNC--1.0-red.svg"></a></p>

<p align="center"><strong>Give each AI account its own workspace and route. Check the public IP before opening it.</strong></p>

<p align="center">
  <a href="https://github.com/wjc2222/ai-network-manager/releases/download/0.1.0/AI-Network-Manager-0.1.0-macOS-arm64.dmg">Mac DMG · Apple Silicon</a> ·
  <a href="https://github.com/wjc2222/ai-network-manager/releases/download/0.1.0/AI-Network-Manager-0.1.0-Windows-x64.msi">Windows installer</a> ·
  <a href="https://github.com/wjc2222/ai-network-manager/releases/download/0.1.0/AI-Network-Manager-0.1.0-Windows-x64.zip">Portable ZIP</a> ·
  <a href="https://github.com/wjc2222/ai-network-manager/releases/download/0.1.0/SHA256SUMS-0.1.0.txt">SHA-256 checksums</a> ·
  <a href="docs/guide.md">Illustrated guide (Chinese)</a> ·
  <a href="README.md">简体中文</a>
</p>

**[0.1.0](https://github.com/wjc2222/ai-network-manager/releases/tag/0.1.0) · macOS arm64 and Windows x64**. Both builds include Mihomo 1.19.33. Clash Verge is optional.

**Mac** requires Apple silicon, macOS 13 or later and a stable installation of Chrome or Edge. Drag the app from the DMG to Applications. This build uses an ad hoc signature without Apple notarization. See the [Mac guide (Chinese)](docs/macos.md) for checksums, first launch and build instructions.

Use a fixed residential IP for Claude, a subscription node for ChatGPT and a separate browser profile for Gemini. Pick an account, review its route and launch the workspace. Existing browser tabs and your local Codex setup keep their settings.

![Overview showing the active account, connection, traffic and reminders](docs/showcase/overview.png)

*Screenshots show the running application with sample accounts and network data.*

## What each account remembers

- **Workspace** — Each account and launch option has its own profile directory. Group accounts with tags, add notes and search by name. Copy a route to another account while keeping its sign-in data separate.
- **Network** — Check running windows, the observed exit IP, live traffic and recent route performance. Verify the route after switching accounts. Only one managed route runs at a time.
- **Reminders** — Record quota resets and membership end dates separately. Track subscription expiry when available. Account dates are entered manually. The manager does not read billing pages.

![Accounts with default launch options, routes and reminders](docs/showcase/accounts.png)

| App | Web | Desktop (Windows only) |
| --- | --- | --- |
| ChatGPT | Chrome, Edge, Edge app mode | Native launch is disabled to keep local Codex separate |
| Claude | Chrome, Edge | Compatible Claude Desktop installations |
| Gemini | Chrome, Edge | Google Antigravity is a separate launch option |

Compatible desktop apps can use their existing installation. Sign in through the website or client, check the account menu, then record your confirmation in the manager. The manager does not sign you in or detect the identity on a web page.

## Choose a route

| Available network | Connection order | Expected exit |
| --- | --- | --- |
| Clash subscription | App → node | Optional IPv4. Without one, pin the first matching pair of results for this session |
| Reachable residential proxy | App → residential proxy | Fixed public IPv4 |
| Residential proxy requiring a first hop | App → manual or automatic subscription node → residential proxy | The residential IP must still match after changing the first hop |

**Only know the proxy endpoint?** Choose the protocol supplied by the provider, enter the proxy details and select Detect exit. The manager sends HTTPS requests to ipify and Amazon through the same local proxy port. If they agree, confirm the observed IPv4. One check cannot establish that the address will remain static. A failed residential route does not automatically fall back to the subscription node alone or to a direct connection.

<details>
<summary><strong>Explore routes, subscriptions and diagnostics</strong></summary>

Check the order of the hops and identify the final exit.

![Route details](docs/showcase/routes.png)

Discover cached Clash Verge subscriptions or import YAML and HTTPS subscriptions. Distinguish identically named plans by expiry date and traffic when supplied. Original order, aliases and unsupported entries remain visible. Potentially sensitive names are masked. Search by name, filter by protocol, save favourites and test latency for one node, one plan or all plans while the route is stopped.

![Subscriptions and node list](docs/showcase/nodes.png)

Review exit checks, DNS results and sampled process connections. On Mac, copy a test URL into the managed browser. Windows offers embedded checks. Node latency, full route verification time and download speed measure different things.

![Environment checks](docs/showcase/checks.png)

</details>

## First run

1. On Mac, use the DMG as described above. On Windows, install the MSI or extract the full ZIP into a new directory and run `AI网络管理.exe`. If an earlier MSI is installed, including another build numbered 0.1.0, fully exit from the tray and uninstall it in Windows Settings first. User data is retained. Run one version at a time.
2. Start setup from Overview or add an account in Accounts. Pick a local name, a launch option and a route. Supply your own subscription or proxy details.
3. Save, verify and open the workspace, or save the configuration for later. The app includes searchable offline guides in Chinese.
4. Stop the route or exit from the tray. Closing the main window may leave the app running.

### Scope and privacy

Default protection covers windows launched by the manager. The dedicated core listens on loopback and leaves the host Clash configuration, system proxy, DNS, TUN and firewall settings intact. There is no system-wide kill switch. Sampling may miss short connections. Verify external login callbacks, helper processes, DNS, IPv6 and WebRTC separately.

On Mac, AES-256-GCM protects settings with a key stored in Keychain. Windows DPAPI protects the settings database for the current user. Browser and client profiles remain on disk and may be accessible to other processes running as that user. Removing an account keeps its sign-in directory. See [privacy and network access](docs/privacy.md).

## Build from source

For macOS, follow the [Mac build instructions](docs/macos.md). For Windows, use Windows x64, CPython 3.11.9 x64 and PowerShell 7. Run the following commands from the repository root. To reproduce the published Windows 0.1.0 installer and portable ZIP, use the [original Windows build commit 8d28d6f](https://github.com/wjc2222/ai-network-manager/tree/8d28d6f012f6d2249c27614df132c3ca13f1fa58).

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r .\windows_build\requirements.lock
.\.venv\Scripts\python.exe -B .\scripts\prepare_core.py
.\.venv\Scripts\python.exe -B main.py
```

The preparation script downloads and checks the pinned Mihomo release. For offline setup, use `--archive` with the [upstream ZIP](THIRD_PARTY_NOTICES.md#随包的-mihomo). Tests also require Node.js. Use a new output directory for each build.

```powershell
.\scripts\check.ps1 -Python .\.venv\Scripts\python.exe
.\build.ps1 -Python .\.venv\Scripts\python.exe -OutputParent .\dist
```

## Publishing a new version

Windows and Mac share `__version__` in `claude_net/__init__.py`. Update the [release notes](RELEASE.md), download links in both languages and changelog together. Pushing the release notes to `main` triggers the [release workflow](.github/workflows/release.yml). Once both platforms pass tests and build successfully, one GitHub Release contains the MSI, portable ZIP, DMG, sources and checksums. Reruns preserve the assets of existing releases.

## License and copyright

Copyright (c) 2026 AI Network Manager Contributors

Original project material in this tree is available under the [MIT + NO CLAUDE License (MITNC-1.0)](LICENSE). This source-available license excludes Anthropic and the other parties defined in Section 2. Independent users may choose their tools for their own purposes. Redistributors must retain the copyright notice, permission notice and Section 2 restrictions. See the license for the full terms.

Releases starting with the 0.1.0 rebuild use MITNC-1.0. Copies previously distributed under MIT retain their original terms. Use the SHA-256 checksums on the release page to distinguish builds with the same version number. Bundled components retain their own licenses. Product names and marks belong to their respective owners.

[Changelog](CHANGELOG.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Component notices](THIRD_PARTY_NOTICES.md)
