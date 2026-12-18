#!/usr/bin/env bash
# Connects the night bot (Claude API) to One English.
# Run on the server as root:  bash bot-setup.sh [domain]
# The key is typed here (hidden) and goes only to /etc/one-english/env. It is never printed.
set -euo pipefail
DOMAIN=${1:-english.inbrain.kz}
ENV=/etc/one-english/env
APP=/opt/one-english
[ "$(id -u)" = 0 ] || { echo "Run as root"; exit 1; }
[ -f "$ENV" ] || { echo "$ENV not found: install One English first"; exit 1; }

read -rsp "Claude API key (hidden): " KEY; echo
KEY=$(printf '%s' "$KEY" | tr -d '[:space:]')
[[ "$KEY" =~ ^sk-ant-[A-Za-z0-9_-]+$ ]] || { echo "This does not look like a Claude API key (sk-ant-…). Nothing saved."; exit 1; }

CODE=$(printf 'header = "x-api-key: %s"\nheader = "anthropic-version: 2023-06-01"\n' "$KEY" \
  | curl -sS -o /dev/null -w '%{http_code}' -K - https://api.anthropic.com/v1/models || echo "000")
case "$CODE" in
  200) echo "Claude API : the key works" ;;
  000) echo "Claude API : the server cannot reach api.anthropic.com. Nothing saved."; exit 1 ;;
  401|403) echo "Claude API : the key was refused ($CODE). Nothing saved."; exit 1 ;;
  *) echo "Claude API : unexpected answer $CODE. Nothing saved."; exit 1 ;;
esac

cp -p "$ENV" "$ENV.bak-$(date +%Y%m%d-%H%M%S)"
OE_NEW_KEY="$KEY" python3 - "$ENV" <<'PY'
import os, sys
path = sys.argv[1]
new = {"OE_ANTHROPIC_API_KEY": os.environ["OE_NEW_KEY"]}
lines = [l for l in open(path).read().splitlines() if l.split("=", 1)[0] not in new]
lines += [f"{k}={v}" for k, v in new.items()]
tmp = path + ".tmp"
with open(tmp, "w") as f:
    f.write("\n".join(lines) + "\n")
st = os.stat(path); os.chown(tmp, st.st_uid, st.st_gid); os.chmod(tmp, st.st_mode)
os.replace(tmp, path)
print("Saved: OE_ANTHROPIC_API_KEY")
PY
unset KEY
ls "$ENV".bak-* 2>/dev/null | sort | head -n -3 | xargs -r rm -f

systemctl restart one-english-api one-english-jobs
for i in $(seq 1 20); do
  curl -fs "https://$DOMAIN/api/health" >/dev/null 2>&1 && break; sleep 1
done
echo "API health: $(curl -s -o /dev/null -w '%{http_code}' "https://$DOMAIN/api/health")"
echo "Test answer: $(sudo -u oneenglish bash -c "set -a; . $ENV; set +a; cd $APP/backend && $APP/venv/bin/python -m app.jobs bot-check" 2>/dev/null | tail -1)"
echo "Done. Open «Бот» → «Проверка» in the platform."
