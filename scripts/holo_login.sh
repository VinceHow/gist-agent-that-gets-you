#!/bin/bash
# One-off: give Holo a saved, logged-in browser profile for a site (default: Google Calendar).
# Run it on your laptop, open the live view link it prints, and log in yourself (Holo never types your password).
# The login is saved to your H Company account's default browser profile when the session ends.
# Usage: bash scripts/holo_login.sh [url]
URL="${1:-https://calendar.google.com/calendar/r/week}"
W='agent.environments[kind=web]'
holo run -a h/web-surfer-pro --max-time 900 \
  -o "$W.start_url=$URL" \
  -o "$W.use_default_browser_profile=true" \
  -o "$W.persist_browser_profile=true" \
  "Open $URL and wait. The user will log in themselves through the live view: never type an email, password or code yourself. Check every 20 seconds. As soon as you can see the signed-in page (for a calendar: the week view), answer exactly 'Logged in' and stop. If after 12 minutes nobody has logged in, answer 'Not logged in'."
