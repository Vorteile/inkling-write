#!/usr/bin/env bash
# restart the local web app (Git Bash); waits for the ready line
cd "$(dirname "$0")/.."
powershell -NoProfile -Command "Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | Where-Object { \$_.CommandLine -like '*app*server.py*' } | ForEach-Object { Stop-Process -Id \$_.ProcessId -Force }"
sleep 1; mkdir -p logs; : > logs/server.log
(PYTHONIOENCODING=utf-8 nohup .venv/Scripts/python.exe -u app/server.py > logs/server.log 2>&1 &)
for i in $(seq 1 120); do grep -qE "ready:|Traceback" logs/server.log 2>/dev/null && break; sleep 1; done
grep -E "ready:|Error|Traceback" logs/server.log | head -5
