# say-my-name

> "Say my name." You speak — the command appears at your prompt.

Natural language in, **one** shell command out — fully local, riding any
OpenAI-compatible endpoint (llama.cpp `llama-server` and friends). A
frontier API model knows bash from its weights; a small local model
can't — but on this narrow domain it doesn't have to. It gets **your
actual shell context injected**: aliases, your personal scripts with
their one-line descriptions *and usage blocks*, recent command history,
cwd contents, git state — plus a hard output contract (emit ONLY the
command, never prose).

Voice-first: pair it with your dictation stack (whisper, Vibe, anything
that yields text) and the trigger is one key hold. Mis-heard words get a
deterministic homophone repair pass against your real tool names before
the model ever sees a retry.

## Install

- Python 3.9+ (stdlib only)
- A local OpenAI-compatible chat endpoint
- zsh for the interactive wrapper

```zsh
git clone <repo-url> && cd say-my-name
export TERMCMD_GATE=http://127.0.0.1:8080   # your llama-server
export TERMCMD_MODEL=local-model            # whatever your server expects

./termcmd "list the files in this directory sorted by size"
./termcmd --card                            # see exactly what gets injected
```

## Use

```zsh
# one-shot: command on stdout
./termcmd "show the biggest file here"

# interactive: the command is typed at YOUR prompt — you press Enter
source smn.zsh
smn show the biggest file here
# or: type "list hidden files here" as if it were a command, press Ctrl-X Ctrl-C
```

Nothing ever auto-runs. Destructive output is never typed at all.

## Layout

| File | Purpose |
|---|---|
| `termcmd` | CLI: utterance → command on stdout. `--card` dumps the context card. Exit codes: 0 ok · 2 UNKNOWN · 3 DANGEROUS · 4 endpoint error. |
| `smn.zsh` | Interactive wrapper: `smn <utterance>` types the command at your prompt via `print -z`; zle widget on `^X^C` transforms the typed request in-place. |
| `demo/bin/` | Example personal tools (`notes`, `backup`) — header comments + usage blocks demonstrate the tool-index format. |
| `tests/run_battery.py` | Battery: nav, personal-tool selection, ports, safety, out-of-scope. Safe outputs are executed and checked; the tool index is scoped to `demo/bin` so it never reads your real `~/.local/bin`. |

## How your tools teach the model

`termcmd` builds the context card live at invocation. For every script in
`~/.local/bin` (or `TERMCMD_BIN_DIRS`) it extracts the leading comment
block: first line = description, `Usage:` lines = subcommands. Write your
scripts' headers like `demo/bin/notes` and the model will pick **your**
tool — with the right subcommand — instead of a generic command.

## Safety model

- The model is never trusted: destructive patterns (`rm -r`, `dd`,
  `mkfs`, `shred`, pipe-to-shell) trip exit code 3 and are **blocked
  from being typed**.
- Default UX is review-then-Enter — the model assembles, you execute.
- The context card is real user data (aliases, history, cwd). Send it
  **only to a localhost endpoint**; never to a remote API.
- History lines that look like secrets (passwords, tokens, keys) are
  filtered out of the card.
- The test harness executes only allowlisted read-only commands.

## Lessons from building it (all found by execution, not inspection)

1. **Tool names alone are not enough** — the model picked a
   similarly-named wrong tool until descriptions *and usage blocks* went
   into the card. Usage blocks are what fix subcommand selection too.
2. **Small-model attention is a seesaw** — teaching `journalctl --user`
   made it answer *port* questions with journalctl; every rule steals
   attention from its neighbors. Fix with explicit contrast rules, and
   when that stops scaling, move the decision into a grammar-locked
   typed router.
3. **Small models lawyer contracts** — asked for a poem, it emitted
   `echo "Capybaras are…"`. Forbid the loophole by name.
4. **Verify by execution** — `lsof` without `-nP` prints the port as its
   `/etc/services` name (5432 → `postgresql`), so a string check on the
   command passes while the output is wrong. Execute and match real
   output.

## License

MIT — see `LICENSE`.
