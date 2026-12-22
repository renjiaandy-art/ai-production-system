#!/bin/bash
cd "$HOME/AI生产系统"; export PATH="$PWD/node/bin:$PATH" WRANGLER_SEND_METRICS=false NODE_OPTIONS=--max-old-space-size=4096
if ! curl -s -m2 -o /dev/null http://127.0.0.1:8789/api/ping; then
  nohup ./node_modules/.bin/wrangler pages dev web --d1 DB=local --ip 0.0.0.0 --port 8789 --persist-to state > dev.log 2>&1 &
  for i in $(seq 1 60); do curl -s -m2 -o /dev/null http://127.0.0.1:8789/api/ping && break; sleep 1; done
fi
# 本机免密登录：令牌只在本机 loader.json，换一次性登录码后打开浏览器
CODE=$(cadenv/bin/python3 -c 'import json,urllib.request as u;t=json.load(open("loader.json"))["node_token"];print(json.load(u.urlopen(u.Request("http://127.0.0.1:8789/api/node/local-code",data=b"{}",method="POST",headers={"Authorization":"Bearer "+t}),timeout=8))["code"])' 2>/dev/null)
open "http://127.0.0.1:8789/${CODE:+api/local?c=$CODE}"

# 演示用固定公网通道（删除 ~/AI生产系统/tunnel.token 即关闭）
[ -f $HOME/AI生产系统/tunnel.token ] && ! pgrep -f "cloudflared tunnel" >/dev/null && (nohup $HOME/AI生产系统/cloudflared tunnel --no-autoupdate run --token $(cat $HOME/AI生产系统/tunnel.token) >$HOME/AI生产系统/tunnel.log 2>&1 &)

# CAD 实体导出服务(STEP/IGES)
[ -x $HOME/AI生产系统/cadenv/bin/python3 ] && ! curl -s -m2 -o /dev/null http://127.0.0.1:8791/ping && (cd $HOME/AI生产系统 && nohup cadenv/bin/python3 cad_srv.py > cad.log 2>&1 &)

# AG agent 服务（API 接入/岗位分工/对话/报价/知识库/标准件库），本机 127.0.0.1:8792
[ -x $HOME/AI生产系统/cadenv/bin/python3 ] && ! curl -s -m2 -o /dev/null http://127.0.0.1:8792/ping && (cd $HOME/AI生产系统 && nohup cadenv/bin/python3 ag/agsrv.py > ag.log 2>&1 &)

# 局域网广播：车间电脑/手机/电视在浏览器输 http://aiscxt.local:8789 即可打开（不用记 IP）
# 有常驻广播时避免重复注册。其他安装环境继续使用原有启动方式。
if ! launchctl list 2>/dev/null | grep -q '[.]mes[.]lan$'; then
IP=$(ipconfig getifaddr en0 || ipconfig getifaddr en1)
if [ -n "$IP" ]; then pkill -f "dns-sd -P AI生产系统" 2>/dev/null; (nohup dns-sd -P "AI生产系统" _http._tcp local 8789 aiscxt.local "$IP" path=/ > $HOME/AI生产系统/mdns.log 2>&1 &); fi
fi
