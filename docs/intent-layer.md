# The intent layer: what this repo already does, and the path to a desktop agent

A design note. Public on purpose: everything claimed here is checkable
against the code and tests in this repository, and the counts are taken
from the same commit that carries this file.

## Why this note exists

In December 2026 a frontier vendor shipped a desktop agent that watches
the whole screen and acts inside the user's signed-in sessions. Within
days, open-source clones reproduced the mechanics: see the screen, click
and type, loop. Those clones are the eyes and hands. They are not the
part that decides what an agent may do and who confirms it. That part is
the intent layer, and it is what this repository contributes. This note
states what is implemented today, what a desktop agent adds, and the path
from here, so that a team evaluating the approach can read the contract
before reading the code.

## The contract

One utterance becomes one command, typed at your prompt, and a person
presses Enter. The engine's authority ends at stdout; nothing executes on
its own. This is the smallest unit of delegation that still saves the
typing: zero autonomy, full hands-free assembly. Every design decision
below follows from keeping that unit atomic and human-ratified.

## What is implemented today

**Intent capture.** Speech is transcribed locally, push-to-talk, nothing
resident between uses. Phonetic drift is handled by a spoken-form map that
is extended only from recorded misses, never speculatively.

**The context card.** On every call the model receives a fresh snapshot of
the real machine: the tools on the PATH with one-line descriptions, aliases,
recent history, the working directory, and git state where present. The
model's job shrinks from "know everything" to "pick and assemble from what
is demonstrably there." In the A/B documented in the README, deleting the
tool index did not change the answers for system tools, which is how we
know the card, not the weights, is doing that work.

**Intent to action.** A quantized 3B coder model, served locally, turns
the utterance plus the card into a command. A model that size is not asked
to match a frontier model's breadth; it is asked to do one bounded job on
one known machine, which it does.

**A deterministic finalize chain.** The model's answer is not trusted as
written. It passes through normalization, a resolver whose evidence wins
over the model's own installed answer, which in turn wins over history,
and a chain of named repair functions. Every repair exists because a real
utterance failed, and every repair carries a unit test; deterministic
repairs are preferred over prompt changes because the model's cleverness
is sampled and the safety net is code you can read. Prose refuses as
UNKNOWN rather than guessing.

**The gate.** A DANGEROUS class withholds unrecoverable shapes only:
filesystems, databases, boot, firewall. The kill family is deliberately
left to the Enter key; the engine is not a babysitter, it is a compiler
with one hard stop.

**Measurement.** The unit suite is 218 tests at this commit (the live
battery is deselected without a local endpoint). A seeded corpus of 535
utterances at this commit runs through the real engine path against an
invariant oracle: navigation targets must exist, file verbs read instead
of execute, prose refuses, dangerous shapes are withheld. The sweep
reports its misses; a safety story you cannot falsify is marketing.

**Delivery.** The command is typed at the prompt through the shell's own
edit buffer, so review, history, and the Enter key behave exactly as they
always have.

## What a desktop agent adds

Two capabilities, and a loop. Perception: a model reading the screen.
Actuation: primitives that click, type, and navigate across applications.
The loop: observe, propose, act, observe. The open-source clones show the
mechanics are a few tens of megabytes of code. What they do not show is a
contract, because a clone that streams the screen to a model and lets it
act has already made the only decision that matters: it chose autonomy and
a vendor-side safeguard. The intent layer in this repository is the
opposite choice, and the rest of this note is how to keep it while adding
eyes and hands.

## The path

No dates are promised here; the order is what matters.

1. **Perception on demand, not a feed.** A local vision model describes
   the active window when an intent needs it. The context card grows a
   screen section the way it carries the PATH today: a snapshot taken for
   this utterance, not a continuous stream sent anywhere.
2. **An action vocabulary with classes.** Each application gets a small
   set of primitives, and each primitive gets a class the way commands do
   today. Unrecoverable shapes are withheld; consequential shapes wait for
   a human; the rest may run once the pattern has earned it in the sweep.
3. **A policy layer.** An allowlist of applications and sessions the agent
   may touch, written by the operator, with per-application rules: never
   the password manager, never a records system unless the operator opened
   it for this task. This is the piece an IT department can audit, and the
   piece a vendor-side safeguard cannot give them.
4. **Fine-tuning on the environment.** The small model is tuned on the
   tools, idioms, and repair history of the place it runs. Bounded jobs
   are won by scope: the model gets better at your work, not at
   everything.
5. **Operations on hardware you control.** No vendor in the data path, an
   audit log of every proposed and ratified action, and the model served
   from the same box or the same rack as the data it touches.

## What we deliberately do not build

A continuous feed of a desktop to someone else's model. Safeguards that
exist only on the vendor's side. Autonomy without ratification. Each of
those is a product decision somewhere else; here they are non-goals, and
the test suite is how we keep them that way.

## How to evaluate it yourself

Clone the repository, point it at any local OpenAI-compatible endpoint,
run the unit suite, then run the corpus sweep and add your own utterances.
The numbers in this note come from those two commands, in this commit.

Capybara Consulting builds and operates this stack for organizations that
need it on their own hardware: capybaraconsulting.agency.
