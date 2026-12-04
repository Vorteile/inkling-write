@echo off
chcp 65001 >nul
rem Inkling · 点拨：双击启动。检查 Ollama（用外置 API 时跳过）-> 启动本机服务（最小化窗口）-> 打开浏览器。
rem 同时启动浮窗（app\popup.py，平时看不见：在任何程序里复制英语句子，或选中后按 Ctrl+Alt+H）。
rem 关闭名为 "inkling-write" 的窗口即停止服务，浮窗约半分钟后跟着退出。
cd /d "%~dp0"

if not exist .venv\Scripts\python.exe (
  echo 还没安装：请先双击 安装.bat。
  pause
  exit /b 1
)
if not exist logs mkdir logs

curl -s -o nul http://127.0.0.1:8765/ && goto open

rem 用外置 API（config.json 里 "backend": "openai"）时不需要 Ollama
if exist config.json findstr /c:"\"openai\"" config.json >nul && goto server
curl -s -o nul http://127.0.0.1:11434/api/tags
if errorlevel 1 (
  echo 正在启动 Ollama ...
  if exist "%LOCALAPPDATA%\Programs\Ollama\ollama app.exe" (
    start "" "%LOCALAPPDATA%\Programs\Ollama\ollama app.exe"
  ) else (
    start "ollama" /min ollama serve
  )
)

:server
echo 正在启动服务（第一次加载模型约半分钟）...
start "inkling-write" /min cmd /c "set PYTHONIOENCODING=utf-8&& .venv\Scripts\python.exe -u app\server.py > logs\server.log 2>&1"

set /a n=0
:wait
timeout /t 1 /nobreak >nul
curl -s -o nul http://127.0.0.1:8765/ && goto open
set /a n+=1
if %n% lss 120 goto wait
echo 服务两分钟内没有启动，请看 logs\server.log
pause
exit /b 1

:open
rem 已经在运行的话，popup.py 自己会退出
start "" .venv\Scripts\pythonw.exe app\popup.py
start "" http://127.0.0.1:8765/
exit /b 0
