#!/usr/bin/env bash
# Connects the Binotel telephony to One English: incoming calls become leads in the CRM.
# Run on the server as root:  bash binotel-setup.sh [domain]
# The key and the secret are typed here (the secret hidden) and go only to /etc/one-english/env.
set -euo pipefail
DOMAIN=${1:-english.inbrain.kz}
ENV=/etc/one-english/env
[ "$(id -u)" = 0 ] || { echo "Run as root"; exit 1; }
[ -f "$ENV" ] || { echo "$ENV not found: install One English first"; exit 1; }

ask() { # ask VAR "question" hidden(0/1)
  local v; if [ "$3" = 1 ]; then read -rsp "$2: " v; echo; else read -rp "$2: " v; fi
  v=$(printf '%s' "$v" | tr -d '[:space:]')
  if [ -n "$v" ] && ! [[ "$v" =~ ^[A-Za-z0-9_.-]+$ ]]; then echo "   unexpected characters, value skipped"; v=""; fi
  printf -v "$1" '%s' "$v"
}
ask KEY    "Binotel API Key" 0
ask SECRET "Binotel API Secret (hidden)" 1
[ -n "$KEY" ] && [ -n "$SECRET" ] || { echo "The key and the secret are both needed. Nothing saved."; exit 1; }

# the secret goes in the request body through stdin, never in the command line
ANSWER=$(KEY="$KEY" SECRET="$SECRET" python3 - <<'PY'
import json, os, time, urllib.request
body = json.dumps({"timestamp": int(time.time()) - 3600, "key": os.environ["KEY"], "secret": os.environ["SECRET"]}).encode()
req = urllib.request.Request("https://api.binotel.com/api/4.0/stats/all-incoming-calls-since.json", data=body,
                             headers={"Content-Type": "application/json"})
try:
    d = json.load(urllib.request.urlopen(req, timeout=20))
except Exception as e:  # noqa: BLE001
    print("ERROR " + type(e).__name__ + ": " + str(e)[:200]); raise SystemExit
if d.get("status") != "success":
    print("ERROR " + str(d.get("message") or d.get("code") or "refused")[:200]); raise SystemExit
calls = d.get("callDetails") or {}
print("OK incoming calls in the last hour: %d" % len(calls))
PY
)
echo "Binotel: $ANSWER"
[[ "$ANSWER" == OK* ]] || { echo "Nothing saved. Check the key and the secret."; exit 1; }

cp -p "$ENV" "$ENV.bak-$(date +%Y%m%d-%H%M%S)"
KEY="$KEY" SECRET="$SECRET" python3 - "$ENV" <<'PY'
import os, sys
path = sys.argv[1]
new = {"OE_BINOTEL_KEY": os.environ["KEY"], "OE_BINOTEL_SECRET": os.environ["SECRET"]}
lines = [l for l in open(path).read().splitlines() if l.split("=", 1)[0] not in new]
lines += [f"{k}={v}" for k, v in new.items()]
tmp = path + ".tmp"
with open(tmp, "w") as f:
    f.write("\n".join(lines) + "\n")
st = os.stat(path); os.chown(tmp, st.st_uid, st.st_gid); os.chmod(tmp, st.st_mode)
os.replace(tmp, path)
print("Saved:", ", ".join(new))
PY
ls "$ENV".bak-* 2>/dev/null | sort | head -n -3 | xargs -r rm -f

systemctl restart one-english-api one-english-jobs
for i in $(seq 1 20); do
  curl -fs "https://$DOMAIN/api/health" >/dev/null 2>&1 && break; sleep 1
done
echo "API health: $(curl -s -o /dev/null -w '%{http_code}' "https://$DOMAIN/api/health")"
echo "Done. Calls are read every minute, starting from the last ten minutes. Make a test call to the school's number."
