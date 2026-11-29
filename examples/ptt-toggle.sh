#!/bin/sh
# ptt-toggle.sh — minimal toggle-style front-end for smn (reference).
# Bind to a hotkey in your window manager. First press: start
# recording. Second press: stop, transcribe, ask smn, type the
# command at the focused window. Enter stays human.
#
# Dependencies: arecord (alsa-utils) or any recorder via REC_CMD,
# any STT via STT_CMD (default: whisper.cpp's whisper-cli), xdotool.
#
# Overrides: SMN, WHISPER_MODEL, STT_CMD, REC_CMD, WAV, DRY_RUN=1
# (print instead of typing — for trying the loop out safely).
set -u
SMN="${SMN:-$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)/smn}"
WAV="${WAV:-/tmp/smn-ptt.wav}"
MODEL="${WHISPER_MODEL:-$HOME/models/ggml-base.en.bin}"
REC_CMD="${REC_CMD:-arecord -q -f cd}"
STT_CMD="${STT_CMD:-whisper-cli -m "$MODEL" -f "$WAV" -nt}"
PIDF="${WAV}.pid"

if [ -s "$PIDF" ] && kill -0 "$(cat "$PIDF")" 2>/dev/null; then
  # second press: stop recording and finish the loop
  kill -INT "$(cat "$PIDF")" 2>/dev/null
  rm -f "$PIDF"
  sleep 0.3
  text=$($STT_CMD 2>/dev/null | tr -d '\r' | grep -v '^[[:space:]]*$' | head -n 1)
  if [ -z "$text" ]; then
    notify-send smn "nothing heard" 2>/dev/null || echo "smn: nothing heard" >&2
    exit 1
  fi
  cmd=$("$SMN" "$text") || exit $?
  if [ "${DRY_RUN:-0}" = 1 ]; then
    printf 'heard: %s\ntyped: %s\n' "$text" "$cmd"
  else
    # type the command at the focused window; never send Return —
    # the human reviews and presses Enter. That is the product.
    xdotool type --delay 12 "$cmd"
  fi
else
  # first press: start recording
  rm -f "$WAV"
  $REC_CMD "$WAV" >/dev/null 2>&1 &
  echo $! > "$PIDF"
fi
