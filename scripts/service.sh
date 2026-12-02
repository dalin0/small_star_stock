#!/bin/bash
# 服务管理：./scripts/service.sh status|start|stop|restart|logs
LABEL="com.smallstar.dashboard"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
LOG="$HOME/Library/Logs/smallstar"

case "$1" in
  status)
    launchctl print "gui/$(id -u)/$LABEL" 2>/dev/null | grep -E "state|pid" | head -3
    curl -s -o /dev/null -w "HTTP %{http_code}\n" http://127.0.0.1:8008/ 2>/dev/null || echo "服务未响应"
    ;;
  start)
    launchctl bootstrap "gui/$(id -u)" "$PLIST" 2>/dev/null || launchctl kickstart -k "gui/$(id -u)/$LABEL"
    echo "已启动"; sleep 3; curl -s -o /dev/null -w "HTTP %{http_code}\n" http://127.0.0.1:8008/
    ;;
  stop)
    launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null; echo "已停止（不会自动重启）"
    ;;
  restart)
    launchctl kickstart -k "gui/$(id -u)/$LABEL"; echo "已重启"; sleep 4
    curl -s -o /dev/null -w "HTTP %{http_code}\n" http://127.0.0.1:8008/
    ;;
  logs)
    tail -n ${2:-50} "$LOG/err.log"
    ;;
  *)
    echo "用法: $0 {status|start|stop|restart|logs [行数]}"
    ;;
esac
