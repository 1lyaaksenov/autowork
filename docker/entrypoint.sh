#!/bin/sh
# VNC=1 - браузер виден через noVNC (http://localhost:6080/vnc.html), иначе работает скрытый.
set -e

if [ "$VNC" = "1" ]; then
    export HEADLESS=0 DISPLAY=:99
    rm -f /tmp/.X99-lock
    Xvfb :99 -screen 0 1920x1080x24 -nolisten tcp &
    sleep 1
    if [ -n "$VNC_PASSWORD" ]; then
        x11vnc -display :99 -forever -shared -passwd "$VNC_PASSWORD" -rfbport 5900 -localhost -quiet &
    else
        x11vnc -display :99 -forever -shared -nopw -rfbport 5900 -localhost -quiet &
    fi
    websockify --web /usr/share/novnc 6080 localhost:5900 &
    echo "Браузер виден по адресу http://localhost:6080/vnc.html"
else
    export HEADLESS=1
fi

exec "$@"
