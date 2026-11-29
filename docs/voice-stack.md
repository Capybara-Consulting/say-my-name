# The voice stack: global speech-to-text that stays on your machine

*Draft — the benefits writeup for the global STT stack. This can become
the README of its own repository or a docs page here; written
publication-ready (no house specifics).*

Say-my-name's terminal command assembly is one destination of a general
stack: **hold a key, speak, release — clean text appears wherever your
cursor is.** A local Whisper transcribes, a small local language model
cleans up verbal tics, and the same dictation routes by context: prose
in a browser, a reviewable command in a terminal. Nothing phones home.

## The demo moment: kay nines → k9s

Say **"pull up kay nines"** — two spoken words: the digit never exists
in speech, and "K-NINES" is only this page's notation for the
pronunciation. Half a second later, `k9s` is sitting at your shell
prompt.

Nothing in the stack hard-codes that mapping. It happens in two hops:
the acoustic model turns the sounds "kay" + "nines" into the token
`K9s` — spoken word to letter and digit, no hyphen ever entering the
pipeline — and the tool index, built live from your actual `PATH`,
carries the real spelling `k9s` because that tool is really installed
on your machine. The small language model reconciles the two and emits
the command exactly as it exists on your box. **Your PATH is the
dictionary**: you never spell anything, and the system never guesses a
spelling you don't have. When the acoustics aren't that clean, a
deterministic repair layer (sound-shape skeleton + fuzzy match against
the real tool names) catches the mishear — the clever hop is the
model's, the safety net is plain Python you can read.

## Why this matters

**1. Your terminal is the most sensitive text box you own.**
Spoken terminal commands name hosts, IPs, paths, usernames, ports, and
custom tooling — a complete map of your infrastructure. Cloud STT sees
every word; cloud "AI assistants" see the commands and often the
context around them. This stack runs two small models on your own
machine. The endpoint it talks to is 127.0.0.1. There is no account, no
telemetry, no vendor.

**2. Push-to-talk, not ambient listening.**
No wake word, no microphone stream running in the background, nothing
to leak. Audio exists only between key-down and key-up (~2s of
large-v3-turbo transcription on a consumer GPU, ~0.2s of cleanup).
Release the key and the audio is done.

**3. The routing is the feature.**
One dictation habit, two behaviors, decided by what window is focused:
the terminal gets command assembly (your aliases, your tools, your
cwd in scope), everything else gets clean prose. You don't switch
modes; your hands stay where they are.

**4. Small models, commodity hardware.**
Whisper large-v3-turbo (q5) plus a 3B-class coder model. No API key, no
subscription, works offline, warm latency of a couple of seconds end
to end. It runs on the same GPU you already own.

**5. It repairs its own mishearing — deterministically.**
Speech recognition mishears your custom tool names ("which kasm"
arrives as "Witch chasm."). The repair layer fixes homophones with
fuzzy matching, phonetic skeletons, and merged-word splitting — plain
Python, no model, each branch covered by a unit test. When it can't
repair, it degrades to verbatim text, never to a guess.

**6. The model never executes anything.**
The output lands at your prompt for review; Enter is always yours.
Destructive shapes (rm with globs, dd, mkfs, pipe-to-shell) are
flagged by a safety net and never auto-typed at all.

## What the stack is made of

| Piece | What it does |
|---|---|
| Local Whisper server | streaming-free transcription, GPU, initial-prompt biasing for your tool names |
| Local cleanup LLM | removes verbal tics, punctuation, filler — any small instruct model behind an OpenAI-compatible endpoint |
| PTT trigger | a window-manager key binding (hold/release), the same key everywhere |
| Window-aware dispatch | focused window class decides: terminal → command lane, else → verbatim prose |
| Homophone repair | difflib + phonetic skeletons + merged-word split, post-refusal only |
| Command assembly | small coder model + a live context card (aliases, tool index, history, cwd, git state) |

## What you need

Linux with X11 (the dispatch reads the focused window class), any
window manager or hotkey daemon that can bind a hold-and-release key,
a GPU (or patience) for Whisper, and any local OpenAI-compatible
endpoint — llama.cpp's server, Ollama, LM Studio, vLLM all work. The
stack itself is a pair of Python scripts and a few config lines.

## Honest limits

- The command model is 3B-class: brilliant on one-liners, wrong to
  fall back on for pipelines you don't understand. The Enter review
  isn't a formality.
- Small-model seesaws are real: context you don't control (like your
  recent shell history) biases answers. The fix pattern is explicit
  contrast rules in the prompt plus a battery that pins the utterance
  classes you care about — expect to maintain both.
- Repair is tuned for personal tool names; a domain of technical
  vocabulary it doesn't know arrives verbatim and stays verbatim.
