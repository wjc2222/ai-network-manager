@echo off
setlocal
chcp 65001 >nul
"%~dp0AI网络管理.exe" --stop
set "rc=%errorlevel%"
if not "%rc%"=="0" echo 未收到停止确认。请在应用中检查受管线路。
exit /b %rc%
