# 参与 AI 网络管理

## 报告问题或提出建议

先搜索已有 Issue。报告故障时，请写明应用和操作系统版本、最短复现步骤、预期与实际结果。涉及浏览器时，请补充浏览器和扩展版本。提出功能建议时，请说明要完成的任务、当前遇到的困难和期望的操作流程。

公开内容只使用虚构数据。提交前请检查文字、截图、日志和测试样例，移除账号、订阅链接、代理凭据、Cookie、令牌、真实 IP 和个人目录。请勿上传完整配置、诊断包或浏览器资料。

疑似漏洞或凭据泄露请按 [SECURITY.md](SECURITY.md) 私下报告，勿在公开 Issue 或拉取请求中披露细节。

## 运行测试

Apple 芯片 Mac 请按 [Mac 构建说明](docs/macos.md) 配置环境，并使用 `scripts/check_macos.py` 在隔离目录下运行测试。

建议使用 Windows x64、PowerShell 7、CPython 3.11.9 x64 和支持 `node --test` 的 Node.js。完整测试需要先准备内核，部分 TLS 测试依赖 Git for Windows 自带的 OpenSSL。在仓库根目录打开 PowerShell 并执行以下命令。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r .\windows_build\requirements.lock
.\.venv\Scripts\python.exe -B .\scripts\prepare_core.py
.\scripts\check.ps1 -Python .\.venv\Scripts\python.exe
```

如果当前环境已安装依赖，可直接运行 `.\scripts\check.ps1`。脚本默认使用 `python`，以 Qt 离屏模式运行 Python 测试，再用 Node.js 运行浏览器扩展测试。任一套测试失败时，脚本返回非零退出码。

## 提交拉取请求

- 提交前请阅读 [MITNC-1.0 许可](LICENSE)。请确认你有权按该许可贡献原创内容。引入外部代码或资源时请注明来源、版权及许可，保留原有声明。
- 每次聚焦一个问题，说明改动原因、影响范围和关联的 Issue。修复故障时尽量补充能复现原问题的测试。
- 写明实际运行的检查、结果和未验证项。涉及界面、托盘或浏览器交互时，请在对应平台手动核对对应操作，并说明验证环境。
- 提交前检查差异，排除本地配置、真实账号资料、构建产物和无关改动。
