#!/usr/bin/env bash
# The test login for the reviewers of Google Play and the App Store: one phone with its own fixed code.
# Run on the server as root:  bash review-login.sh [domain]
# The phone and the code are typed here and go only to /etc/one-english/env; give the same two to the store's form.
set -euo pipefail
DOMAIN=${1:-english.inbrain.kz}
ENV=/etc/one-english/env
APP=/opt/one-english
[ "$(id -u)" = 0 ] || { echo "Run as root"; exit 1; }
[ -f "$ENV" ] || { echo "$ENV not found: install One English first"; exit 1; }

read -rp "Test phone, a number no real student has (for example +77000000001): " PHONE
PHONE=$(printf '%s' "$PHONE" | tr -cd '0-9')
[[ "$PHONE" =~ ^[78]?[0-9]{10}$ ]] || { echo "This is not a phone number. Nothing saved."; exit 1; }
read -rsp "Code for the reviewer, 6 digits (hidden): " CODE; echo
[[ "$CODE" =~ ^[0-9]{6}$ ]] || { echo "The code must be 6 digits. Nothing saved."; exit 1; }
case "$CODE" in 000000|111111|123456|654321) echo "This code is too simple, choose another. Nothing saved."; exit 1;; esac

cp -p "$ENV" "$ENV.bak-$(date +%Y%m%d-%H%M%S)"
PHONE="$PHONE" CODE="$CODE" python3 - "$ENV" <<'PY'
import os, sys
path = sys.argv[1]
new = {"OE_REVIEW_PHONE": "+" + os.environ["PHONE"], "OE_REVIEW_CODE": os.environ["CODE"]}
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

echo "Test student: $(sudo -u oneenglish bash -c "set -a; . $ENV; set +a; cd $APP/backend && $APP/venv/bin/python -m app.jobs review-account")"
systemctl restart one-english-api one-english-jobs
for i in $(seq 1 20); do
  curl -fs "https://$DOMAIN/api/health" >/dev/null 2>&1 && break; sleep 1
done
echo "API health: $(curl -s -o /dev/null -w '%{http_code}' "https://$DOMAIN/api/health")"
