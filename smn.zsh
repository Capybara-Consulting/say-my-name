# smn — interactive zsh wrapper for termcmd ("say my name").
# Source this from ~/.zshrc:  source ~/Code/terminal-command-lane/smn.zsh
#
# Usage:
#   smn list the files here sorted by size     -> command typed at your
#                                                prompt; YOU press Enter.
#   (in zle) type a request, press ^X^C        -> buffer becomes the command
#
# Nothing auto-runs, ever: destructive output (rm -rf, dd, ...) is blocked
# from typing entirely and only echoed for review.

smn() {
  local out rc card
  # live shell state exported for the context card
  card="$(alias 2>/dev/null; whence -w 2>/dev/null | awk '$2=="function"{print $1" ()"}' | head -50)"
  out="$(TERMCMD_ALIASES="$card" termcmd "$*")"
  rc=$?
  case $rc in
    0) print -z -- "$out" ;;
    2) echo "termcmd: UNKNOWN — not a single terminal command" ;;
    3) echo "termcmd: DANGEROUS, not typing this — review manually:" \
        && echo "  $out" ;;
    *) echo "termcmd: error (gate/model) — see termcmd stderr" ;;
  esac
  return $rc
}

# Optional zle widget: type the request as if it were a command, press
# Ctrl-X Ctrl-C, and the buffer is replaced by the assembled command.
smn-widget() {
  local out rc card
  card="$(alias 2>/dev/null)"
  out="$(TERMCMD_ALIASES="$card" termcmd "$BUFFER")"
  rc=$?
  if [[ $rc -eq 0 ]]; then
    BUFFER="$out"
    CURSOR=${#BUFFER}
  elif [[ $rc -eq 3 ]]; then
    echo "\nsmn: DANGEROUS, buffer untouched: $out"
  else
    echo "\nsmn: rc=$rc, buffer untouched"
  fi
  zle reset-prompt
}
zle -N smn-widget
bindkey '^X^C' smn-widget
