#!/bin/bash
# 用法: macshot.sh 名字 路径 [等待毫秒]
C="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
mkdir -p ~/AI生产系统/shots
"$C" --headless=new --use-angle=swiftshader --enable-unsafe-swiftshader --ignore-gpu-blocklist --hide-scrollbars --no-first-run --user-data-dir=/tmp/rkshot --window-size=${W:-1400,900} --virtual-time-budget=${3:-15000} --screenshot="$HOME/AI生产系统/shots/$1.png" "http://127.0.0.1:8789$2" >/dev/null 2>&1
ls -l ~/AI生产系统/shots/$1.png | awk '{print $5}'
