@echo off
setlocal
cd /d "%~dp0"

rem Поиск интерпретатора Python
set "PY="
if exist "C:\Users\user\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe" set "PY=C:\Users\user\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY where py >nul 2>nul && set "PY=py"
if not defined PY (
    echo Python не найден. Установите Python или укажите путь в этом файле.
    pause
    exit /b 1
)

echo Запуск задачника...
start "Задачник" /min cmd /c ""%PY%" app.py --open"
exit /b 0
