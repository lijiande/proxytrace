@echo off
setlocal

title ProxyTrace Manager
if exist "%~dp0run.py" (
    python.exe "%~dp0run.py" manage
) else (
    "%~dp0ProxyTrace.exe" manage
)
set "proxyTraceExit=%errorlevel%"

echo(
if not "%proxyTraceExit%"=="0" echo ProxyTrace command failed. See the message above.
pause
exit /b %proxyTraceExit%
