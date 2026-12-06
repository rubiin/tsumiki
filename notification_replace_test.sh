#!/usr/bin/env bash
# Visual check for notification replacement.
# Run after restarting Tsumiki so the fixed daemon is the one answering.
set -euo pipefail

APP="Replace Test"
ICON="dialog-information"
PAUSE=0.7

say() { printf '\n== %s ==\n' "$*"; }

say "1/4 replaces_id: one card, five updates (id printed once)"
id=$(notify-send -a "$APP" -i "$ICON" -t 5000 -p \
  "replaces_id: 0%" "first of five updates")
for pct in 25 50 75 100; do
  sleep "$PAUSE"
  notify-send -a "$APP" -i "$ICON" -t 5000 \
    -r "$id" "replaces_id: ${pct}%" "same notification id=$id"
done

say "2/4 x-canonical-private-synchronous (volume style, replaces_id=0)"
for pct in 10 30 60 100; do
  notify-send -a "$APP" -i audio-volume-high -t 3000 \
    -h string:x-canonical-private-synchronous:tsumiki-volume \
    "Volume" "Volume ${pct}%"
  sleep "$PAUSE"
done

say "3/4 synchronous hint (progress style, replaces_id=0)"
for n in 1 2 3 4 5; do
  notify-send -a "$APP" -i "$ICON" -t 3000 \
    -h string:synchronous:tsumiki-progress \
    "Progress" "Step $n of 5"
  sleep "$PAUSE"
done

say "4/4 replace after the target expired (id should stay stable)"
id2=$(notify-send -a "$APP" -i "$ICON" -t 800 -p \
  "Short lived" "this one expires")
sleep 1.5
notify-send -a "$APP" -i "$ICON" -u critical -t 5000 \
  -r "$id2" "Revived" "same id=$id2, now critical"

printf '\nDone. Open the date/time popup: history should show the final\n'
printf 'text only (one entry per card), not every intermediate update.\n'
