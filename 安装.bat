@echo off
chcp 65001 >nul
rem Inkling · 点拨：第一次使用前双击运行一次。建 Python 环境 -> 装依赖 -> 下载本机模型 -> 准备 Ollama 模型。
rem 可以重复运行：已经装好的部分会跳过或很快完成。
cd /d "%~dp0"
if not exist logs mkdir logs

rem ---------- 1. Python 环境 (.venv, Python 3.11) ----------
set "UV="
where uv >nul 2>nul && set "UV=1"
if exist .venv\Scripts\python.exe goto deps
echo [1/5] 建 Python 环境 ...
if defined UV goto venv_uv
py -3.11 -m venv .venv 2>nul && goto deps
python -m venv .venv 2>nul && goto deps
echo 没找到 Python。请先安装 Python 3.11（python.org，安装时勾选 Add to PATH），或安装 uv，再重跑本脚本。
pause
exit /b 1
:venv_uv
uv venv --python 3.11 .venv || goto fail

:deps
if defined UV (set "PIP=uv pip install --python .venv\Scripts\python.exe") else (set "PIP=.venv\Scripts\python.exe -m pip install")

rem ---------- 2. PyTorch：有 NVIDIA 显卡装 CUDA 12.8 版，否则装 CPU 版 ----------
.venv\Scripts\python.exe -c "import torch" 2>nul && goto reqs
echo [2/5] 安装 PyTorch（约 3 GB，要等一会儿）...
set "TORCH_INDEX=https://download.pytorch.org/whl/cpu"
where nvidia-smi >nul 2>nul && set "TORCH_INDEX=https://download.pytorch.org/whl/cu128"
echo 使用 %TORCH_INDEX%
%PIP% torch==2.11.0 --index-url %TORCH_INDEX% || goto fail

:reqs
echo [3/5] 安装其他依赖 ...
%PIP% -r requirements.txt || goto fail

rem ---------- 4. 本机模型（亮灯、提示） ----------
echo [4/5] 下载本机模型（第一次约 2.5 GB）...
set PYTHONIOENCODING=utf-8
.venv\Scripts\python.exe app\setup_models.py

rem ---------- 5. 语言模型：本机 Ollama（默认）或外置 API ----------
if exist config.json findstr /c:"\"openai\"" config.json >nul && goto api
echo [5/5] 准备 Ollama 模型 qwen3.5:4b（约 3 GB）...
set "OLLAMA=ollama"
where ollama >nul 2>nul && goto ollama_found
set "OLLAMA=%LOCALAPPDATA%\Programs\Ollama\ollama.exe"
if exist "%OLLAMA%" goto ollama_found
echo 没找到 Ollama。两行对照、骨架、复习要用语言模型，二选一：
echo   1. 安装 Ollama（ollama.com），再重跑本脚本；
echo   2. 用外置 API：把 config.example.json 复制成 config.json，按里面的说明填服务商地址、模型名和 key。
goto done
:ollama_found
curl -s -o nul http://127.0.0.1:11434/api/tags || start "ollama" /min "%OLLAMA%" serve
timeout /t 3 /nobreak >nul
"%OLLAMA%" pull qwen3.5:4b || echo 拉取失败：请确认 Ollama 已经在运行，再重跑本脚本。
goto done
:api
echo [5/5] config.json 里设的是外置 API，跳过 Ollama。用之前请确认地址、模型名和 key 已填好。

:done
echo.
echo 安装完成。以后双击 启动.bat 即可。
pause
exit /b 0

:fail
echo.
echo 安装中断，见上面的错误信息。修好后可以重跑本脚本。
pause
exit /b 1
