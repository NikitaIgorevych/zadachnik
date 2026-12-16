@echo off
echo Creating scheduled task "ZadachnikServer" (runs at logon, hidden)...
schtasks /Create /TN "ZadachnikServer" /TR "wscript.exe D:\Harness\Task\zadachnik\start_server.vbs" /SC ONLOGON /F
if %errorlevel% equ 0 (
  echo SUCCESS: task "ZadachnikServer" created.
) else (
  echo FAILED with code %errorlevel%. If "Access is denied", run this file as Administrator.
)
pause
