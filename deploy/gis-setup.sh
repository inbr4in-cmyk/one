#!/usr/bin/env bash
# Saves the school's key of the 2GIS reviews API for One English (button «Загрузить отзывы 2ГИС»).
# Run on the server as root:  bash gis-setup.sh [domain]
# The key is typed here (hidden) and goes only to /etc/one-english/env. It must be the key 2GIS gave to the school.
set -euo pipefail
DOMAIN=${1:-english.inbrain.kz}
ENV=/etc/one-english/env
[ "$(id -u)" = 0 ] || { echo "Run as root"; exit 1; }
[ -f "$ENV" ] || { echo "$ENV not found: install One English first"; exit 1; }

read -rsp "2GIS reviews API key (hidden): " KEY; echo
KEY=$(printf '%s' "$KEY" | tr -d '[:space:]')
[[ "$KEY" =~ ^[A-Za-z0-9_.-]{8,128}$ ]] || { echo "The key looks wrong. Nothing saved."; exit 1; }

cp -p "$ENV" "$ENV.bak-$(date +%Y%m%d-%H%M%S)"
KEY="$KEY" python3 - "$ENV" <<'PY'
import os, sys
path = sys.argv[1]
new = {"OE_GIS_REVIEWS_KEY": os.environ["KEY"]}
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

systemctl restart one-english-api
for i in $(seq 1 90); do
  curl -fs "https://$DOMAIN/api/health" >/dev/null 2>&1 && break; sleep 1
done
echo "API health: $(curl -s -o /dev/null -w '%{http_code}' "https://$DOMAIN/api/health")"
echo "Done. Open Задачи → Отзывы and press «Загрузить отзывы 2ГИС»."
