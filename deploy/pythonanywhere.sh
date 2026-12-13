#!/usr/bin/env bash
# Put NutriAI on your PythonAnywhere web app, or update it, in one go.
#
# In a PythonAnywhere Bash console (Consoles > Bash), paste:
#
#   bash <(curl -fsSL https://raw.githubusercontent.com/muthoni8/Nutri_Ai/main/deploy/pythonanywhere.sh)
#
# First time: it downloads the code, installs what it needs, asks for your Gemini key and
# Gmail details (typed here, never shown), writes ~/Nutri_Ai/.env and the web app's WSGI
# file, and restarts the site. Run it again later to update: your .env and database stay.
# It needs a web app on the Web tab first (any kind; the "Hello from Flask!" one is fine).
set -euo pipefail

REPO="https://github.com/muthoni8/Nutri_Ai.git"
APP="$HOME/Nutri_Ai"
say() { printf '\n\033[1;32m==> %s\033[0m\n' "$*"; }
fail() { printf '\n\033[1;31m%s\033[0m\n' "$*" >&2; exit 1; }

# ---------------------------------------------------------------- the web app's WSGI file
WSGI="/var/www/$(echo "$USER" | tr 'A-Z' 'a-z')_pythonanywhere_com_wsgi.py"
DOMAIN="$USER.pythonanywhere.com"
if [ ! -f "$WSGI" ]; then
  shopt -s nullglob
  found=(/var/www/*_wsgi.py)
  [ ${#found[@]} -eq 1 ] || fail "No web app found. On the Web tab click \"Add a new web app\" (Flask is fine), then run this again."
  WSGI="${found[0]}"
  DOMAIN="$(basename "$WSGI" _wsgi.py | sed 's/_/./g')"
fi
URL="https://$DOMAIN"

# ---------------------------------------------------------------- the code
if [ -d "$APP/.git" ]; then
  say "Updating the code in $APP"
  git -C "$APP" pull --ff-only
else
  say "Downloading the code to $APP"
  git clone --depth 1 "$REPO" "$APP"
fi

# ---------------------------------------------------------------- what it needs
# The web app's Python version is chosen on the Web tab and can't be read from here, so the
# packages go in for each Python 3.11+ there is (the Gemini package needs 3.11). Already-installed
# ones are skipped.
say "Installing what NutriAI needs (a minute or two)"
installed=0
for py in python3.11 python3.12 python3.13 python3.14; do
  if command -v "$py" >/dev/null 2>&1; then
    echo "  for $py"
    "$py" -m pip install --user --quiet --disable-pip-version-check -r "$APP/requirements.txt" && installed=1 \
      || echo "  (could not install for $py; fine unless your web app uses it)"
  fi
done
[ $installed -eq 1 ] || fail "Couldn't install the packages. Scroll up for the error."

# ---------------------------------------------------------------- settings (.env)
if [ -f "$APP/.env" ]; then
  say "Keeping your settings in $APP/.env"
else
  say "Settings: type each one and press Enter (keys and passwords don't show as you type)"
  read -rsp "  Gemini API key: " GEMINI; echo
  read -rp  "  Gmail address that sends NutriAI's emails: " GMAIL
  read -rsp "  Gmail app password (16 letters): " GPASS; echo
  SECRET="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
  umask 077
  cat > "$APP/.env" <<EOF
GEMINI_API_KEY=$GEMINI
MAIL_USERNAME=$GMAIL
MAIL_PASSWORD=${GPASS// /}
NUTRIAI_SECRET_KEY=$SECRET
NUTRIAI_PUBLIC_URL=$URL
NUTRIAI_HTTPS=1
NUTRIAI_BEHIND_PROXY=1
MAIL_SEND_NOW=1
EOF
  unset GEMINI GPASS SECRET
  echo "  Saved. To change one later: nano $APP/.env, then run this script again."
fi

# ---------------------------------------------------------------- start it
say "Pointing $DOMAIN at NutriAI and restarting it"
cat > "$WSGI" <<EOF
# NutriAI (written by deploy/pythonanywhere.sh). Saving this file restarts the site.
import os, sys
path = "$APP"
if path not in sys.path:
    sys.path.insert(0, path)
os.chdir(path)
from app import app as application
EOF

say "Done. Open $URL in a minute."
echo "  On the Web tab, \"Python version\" must be 3.11 or newer (change it and click Reload if not)."
echo "  If the site shows an error, the Web tab's error log says why."
