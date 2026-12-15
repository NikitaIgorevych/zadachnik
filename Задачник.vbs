Option Explicit
Dim sh, py, app
Set sh = CreateObject("WScript.Shell")
py = "C:\Users\user\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe"
app = "D:\Harness\Task\zadachnik\app.py"
' 0 = скрытое окно, False = не ждать завершения. Запускает сервер и открывает браузер.
sh.Run """" & py & """ -B """ & app & """ --open", 0, False
