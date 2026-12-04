#!/bin/bash
cd "$HOME/rk-mes"; export PATH="$PWD/node/bin:$PATH" WRANGLER_SEND_METRICS=false
if ! curl -s -m2 -o /dev/null http://127.0.0.1:8789/api/ping; then
  nohup ./node_modules/.bin/wrangler pages dev web --d1 DB=local --ip 0.0.0.0 --port 8789 --persist-to state > dev.log 2>&1 &
  for i in $(seq 1 60); do curl -s -m2 -o /dev/null http://127.0.0.1:8789/api/ping && break; sleep 1; done
fi
open http://127.0.0.1:8789/

# 演示用固定公网通道（删除 ~/rk-mes/tunnel.token 即关闭）
[ -f $HOME/rk-mes/tunnel.token ] && ! pgrep -f "cloudflared tunnel" >/dev/null && (nohup $HOME/rk-mes/cloudflared tunnel --no-autoupdate run --token $(cat $HOME/rk-mes/tunnel.token) >$HOME/rk-mes/tunnel.log 2>&1 &)

# CAD 实体导出服务(STEP/IGES)
[ -x $HOME/rk-mes/cadenv/bin/python3 ] && ! curl -s -m2 -o /dev/null http://127.0.0.1:8791/ping && (cd $HOME/rk-mes && nohup cadenv/bin/python3 cad_srv.py > cad.log 2>&1 &)

# AG agent 服务（API 接入/岗位分工/对话/报价/知识库/标准件库），本机 127.0.0.1:8792
[ -x $HOME/rk-mes/cadenv/bin/python3 ] && ! curl -s -m2 -o /dev/null http://127.0.0.1:8792/ping && (cd $HOME/rk-mes && nohup cadenv/bin/python3 ag/agsrv.py > ag.log 2>&1 &)

# 局域网广播：车间电脑/手机/电视在浏览器输 http://rongkai.local:8789 即可打开（不用记 IP）
IP=$(ipconfig getifaddr en0 || ipconfig getifaddr en1)
if [ -n "$IP" ]; then pkill -f "dns-sd -P 荣凯机械" 2>/dev/null; (nohup dns-sd -P "荣凯机械" _http._tcp local 8789 rongkai.local "$IP" path=/ > $HOME/rk-mes/mdns.log 2>&1 &); fi
