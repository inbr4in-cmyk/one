#!/usr/bin/env bash
# App Store screenshots on one simulator.
#   tool/screenshots/take.sh "iPhone 17 Pro Max" build/screenshots/iphone [ru|kk]
set -euo pipefail
device="$1"; out="$2"; locale="${3:-ru}"
mkdir -p "$out"
udid=$(xcrun simctl list devices available | grep -F "$device (" | head -1 | sed -E 's/.*\(([0-9A-F-]{36})\).*/\1/')
[ -n "$udid" ] || { echo "simulator '$device' not found"; exit 1; }
xcrun simctl boot "$udid" 2>/dev/null || true
xcrun simctl bootstatus "$udid" -b >/dev/null
xcrun simctl ui "$udid" appearance light
xcrun simctl status_bar "$udid" override --time 9:41 --dataNetwork wifi --wifiMode active --wifiBars 3 \
  --cellularMode active --cellularBars 4 --batteryState charged --batteryLevel 100

flutter run -d "$udid" -t tool/screenshots/main_shots.dart --dart-define=SHOT_LOCALE="$locale" 2>&1 |
  while IFS= read -r line; do
    case "$line" in
      *"SHOT DONE"*|*"SHOTS DONE"*) echo "done"; pkill -f "flutter_tools.*main_shots.dart" || true; break ;;
      *"SHOT "*) name="${line##*SHOT }"; xcrun simctl io "$udid" screenshot "$out/$name.png" >/dev/null 2>&1 && echo "saved $name" ;;
      *rror*) echo "$line" ;;
    esac
  done
xcrun simctl status_bar "$udid" clear || true
