Option Explicit
Dim sh, py, app
Set sh = CreateObject("WScript.Shell")
py = "C:\Users\user\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe"
app = "D:\Harness\Task\zadachnik\app.py"
' Запускает только сервер в фоне (без открытия браузера).
sh.Run """" & py & """ -B """ & app & """", 0, False
