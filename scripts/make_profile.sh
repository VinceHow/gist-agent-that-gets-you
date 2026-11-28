#!/bin/bash
# Build a logged-in Chromium profile for the agent, in Docker (H Company's documented route; works with 2FA).
# 1) bash scripts/make_profile.sh start   -> open http://localhost:3000, sign in to Google, open Calendar, then
# 2) bash scripts/make_profile.sh finish  -> flushes cookies cleanly and zips to ~/agent-profile.zip
# 3) python scripts/upload_profile.py ~/agent-profile.zip
# The image tag is pinned to the runner's Chromium (150); don't use :latest.
set -e
DIR="$HOME/agent-profile"
case "$1" in
  start)
    docker run -d --name agent-profile -p 127.0.0.1:3000:3000 \
      -e CHROME_CLI="--password-store=basic" -v "$DIR:/config" \
      lscr.io/linuxserver/chromium:11e602ae-ls45
    echo "Open http://localhost:3000 , sign in to Google (2FA is fine), open calendar.google.com, then run: bash $0 finish" ;;
  finish)
    docker exec agent-profile pkill -INT -o chromium || true
    sleep 4
    docker rm -f agent-profile
    cd "$DIR/.config/chromium" && rm -f ~/agent-profile.zip && zip -qr ~/agent-profile.zip .
    echo "Zipped to ~/agent-profile.zip (a secret). Next: python scripts/upload_profile.py ~/agent-profile.zip" ;;
  *) echo "usage: bash $0 start|finish" ;;
esac
