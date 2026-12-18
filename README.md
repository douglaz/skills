# douglaz/skills

Shared agent skills for [Claude Code](https://claude.com/claude-code) and
[OpenAI Codex](https://github.com/openai/codex). The repo collects the
tools I use for PR landing, fleet supervision, Lightning operations, code
simplification and writing checks.

Each skill sticks to the shared agent-skills format, so the same source can be
installed into both tools.

## Repository gate

Run `./check.sh --fast BASE` before moving on from a local change. Pass the commit
the candidate is based on. The gate considers committed, staged, unstaged and
untracked changes. It checks whitespace and runs the selected tests in parallel,
printing why each file was selected and the total wall time. Any failure blocks.
The fast gate uses GNU `timeout` to stop the run at the 120-second budget and
returns `124` when it reaches that limit.

Each skill and the [shared tools](scripts/units/) run their own tests. The
[test map](check-map.tsv) adds checks for callers in other directories. Changes
to the installer, gate or map, unmapped paths, and empty test selections fall
back to the full gate. `./check.sh --select BASE [TIP]` prints the
selection alone. With a `TIP` it compares the two commits and discovers skill tests
from that tip. Both forms use the current test map.

Run the full `./check.sh` on the same candidate beside the review.

## Available skills

### agents-md

Maintains one managed block in a repo's `AGENTS.md` carrying the portable rules
that keep an agent honest — verified edits, unpiped gates, evidence instead of
assertion — and delegates the beads workflow to `br agents`. Everything outside
the markers stays human-owned and untouched.

```text
/agents-md              # add or refresh the block in this repo
/agents-md --check      # report what is there without writing
```

`AGENTS.md` is the only place a working agreement travels: it is committed, so it
reaches every clone and every machine, and both Claude Code and Codex read it. A
lesson recorded in a local config is lost the moment someone works on another box.

Rules earn a place in the block only if they apply to essentially any repo, an
agent gets them wrong by default, and you can name the incident that produced
them — it is copied everywhere, so bloat gets the whole thing ignored.

### complexity-reducer

Reduces code complexity by deleting, collapsing, inlining, and simplifying code
while preserving behavior. Rust-first, with guidance that also applies to Bash
and other languages.

Claude Code:

```text
/complexity-reducer simplify this Rust module without changing behavior
```

Codex:

```text
Use the complexity-reducer skill to reduce ceremony in this code while preserving behavior.
```

### voice-dna

Checks and rewrites public-facing prose against a direct, human writing style:
short paragraphs, concrete verbs, contractions, and no AI-shaped filler.

Claude Code:

```text
/voice-dna check this README section
```

Codex:

```text
Use the voice-dna skill to check this announcement draft.
```

### lnd-payments

Operates a Kubernetes-hosted lnd node through `kubectl exec` and `lncli` for
Lightning invoice decode, receive, pay dry-run/send, watch, and payment tracking
workflows, plus a proof-of-payment certificate (HTML with in-browser preimage
check, or PNG) for settled sends. Node-specific selectors live outside the
public skill in XDG config or environment variables.

Claude Code:

```text
/lnd-payments pay this invoice lnbc...
```

Codex:

```text
Use the lnd-payments skill to decode this invoice and dry-run payment.
```

### flight-search

Searches and compares flights on Google Flights through the gstack `browse`
headless daemon: itineraries, the nearby-dates price grid, and who sells each
fare. Infers the origin airport from memory or the machine's location, looks up
event dates when the user only names a conference, recommends one itinerary,
and hands the choice to an airline booking skill (`copa-booking` for Copa).

Claude Code:

```text
/flight-search I want to go to Atlanta for TABConf, find me flights
```

Codex:

```text
Use the flight-search skill to compare ASU to MIA round trips around Nov 3-10.
```

### copa-booking

Books a Copa Airlines itinerary on copaair.com up to the payment page by
driving the user's real Google Chrome over the DevTools protocol. The site's
bot protection blocks automation browsers, so the user clears the challenge and
logs into ConnectMiles once in a dedicated Chrome profile; the skill then runs
the booking-panel search, reads the full fare matrix from Copa's plan API,
selects fare families, auto-fills the passenger from the profile, declines
paid extras, and stops on the card form. `references/copa-site-notes.md`
records the site's routes, element ids, and quirks.

Claude Code:

```text
/copa-booking book CM 296 / CM 880 out Oct 8, CM 891 / CM 291 back Oct 17, Economy Classic
```

Codex:

```text
Use the copa-booking skill to start a Copa booking ASU-PTY Dec 12-19 with a checked bag.
```

### browser-vm

Opens, reads, logs into and clicks through web pages in a real Chromium that
runs inside an isolated NixOS virtual machine, driven from the host over the
DevTools protocol. `vm/` holds the machine's NixOS configuration: one
unprivileged user, no route to the host's loopback, the LAN or overlay
networks, its own Nix store image, and the browser's debug port reachable only
through an SSH tunnel on `127.0.0.1`. `scripts/browser-vm` builds and starts it
as a memory-capped `systemd-run --user` unit and drives tabs (`open`, `text`,
`elements`, `fill`, `click`, `wait`, `shot`); secrets go to the page over stdin,
piped from the user's password manager. Logins persist in the VM's profile.
The default Captcha Assist build requires noninteractive SSH read access to
its private source repository. If you lack access, set
`BROWSER_VM_EXTENSION=nopecha` on every `up`. Once the VM starts, pipe the
NopeCHA API key to `browser-vm nopecha-key` on stdin. Captcha Assist takes the
key through `captcha-assist-key` on stdin. A restart that switches extensions
reports the change. Each extension stores its key separately. After a switch,
run `captcha-assist-key --check` or `nopecha-key --check` for the selected extension.
`isolation-check` prints what the guest can and cannot reach.
Optionally, `vpn set` takes a WireGuard config on stdin and the guest then
sends all its traffic through that tunnel, staying offline if the tunnel
cannot be set up.

Claude Code:

```text
/browser-vm log into the staging dashboard with the account in the password manager and screenshot the usage page
```

Codex:

```text
Use the browser-vm skill to open https://example.com/pricing and tell me what the Team plan costs.
```

### pr-with-codex-bot-review

Opens and lands GitHub pull requests through the `chatgpt-codex-connector`
review bot, with guidance for CodeRabbit when it is configured. Covers PR body
drafting, local gates, a local Claude pre-review before push so the bots
review the good version of the diff, bot re-triggers, review comment handling,
force-push amends, and squash-merge cleanup. `scripts/pr-watch` waits on a PR's bot
rounds and CI in the background. It posts `@codex review` itself when no round names the tip or
when `bot-gate` needs its second, anchoring request, and exits as soon as someone has to
act. `scripts/confirm-landing` waits for the squash merge, verifies the landed tree,
and refreshes the local base.

Claude Code:

```text
/pr-with-codex-bot-review ship this branch
```

Codex:

```text
Use the pr-with-codex-bot-review skill to open this PR and handle the bot review.
```

Best fit: you want a GitHub PR carried from local changes through review-bot
feedback and merge.

Ships with `scripts/bot-gate`, which reports whether anything says the review bots are
still working on the *current* tip, or have left findings nobody dispositioned: a submitted
review naming this tip, no PENDING review, no `@codex review` request left unanswered (one
newer than the wrapper has not reported; one older only counts as answered when a completed
round separates it from any earlier round-start, since the wrapper after a request can
otherwise be an already-running round's submission), no `eyes` reaction newer than the
wrapper, no base mutation lacking such a provably-fresh later review request (a retarget
grows the diff without moving the head), and zero unresolved threads from either gated bot. It fails closed on any API error or missing tool **in the signals that feed those six** —
a CodeRabbit query failure is reported and does not block, deliberately. Exit 0, 1 blocked,
2 usage, 3 cannot determine, and 4 `BLOCKED_UNATTRIBUTED`. Exits 1 and 4 both refuse the
merge; exit 4 means a round finished without evidence naming its tree, so waiting may not
help. "Cannot determine" is never clearance.

CodeRabbit's status is printed and ignored. It is a PR-level signal, not evidence about a
tree: measured on this repo, CodeRabbit stamped `success`/"Review completed" on a commit
75 seconds after it was pushed while its own reviews were paused. Its review threads still
gate; its green does not.

Exit 0 says `NO_PENDING_EVIDENCE`, not "cleared", and the distinction is the point:
neither bot emits a round-terminal signal, so every conclusion is drawn from absence over a
bounded observation window, which the JSON reports both ends of. It is a stop sign, not a
green light — where the forge can enforce a rule server-side, put it there instead.
`scripts/bot-gate.test` exercises it against a stubbed `gh` — each case
a defect found in review, each shown to go red against the real bug.

### session-supervisor

Scans Claude Code and Codex panes across machines for pending decisions, open dialogs,
and idle work. It also checks Claude Code transcripts for questions missed by pane scans
and can relay answers into guarded Claude Code panes.
The scan reports headless sessions and subagents stalled on a model request or limit retry.
With a plan registry, it also flags missing, misplaced, stale or unreadable plans and near or overdue
targets with stages still to start. It keeps a private overview for the daily owner summary.
It also chairs a review board to rank fleet improvements and measure them after merge.

```text
/session-supervisor check the other sessions for anything that needs me
```

Each machine keeps its own `~/.config/session-supervisor/fleet`. Use `local` for this machine
and `name ssh-target` for each remote machine. The installer creates neither the config
nor state folder.

The watchdog runs outside the supervising session. It can request a stale round through
the guarded relay, close the supervisor's overdue question dialog, and send heartbeats
to an optional standby that alerts when rounds or heartbeats stop. Use
`scripts/launch.sh [--dry-run] watchdog|standby` on the machine running that role. Set the
pane, standby SSH target, and thresholds in `watchdog.conf` in the config folder or in the
environment. Set `SUPERVISOR_TMUX_SOCKET` when the supervisor uses a different tmux server
from the launcher. Alerts need an owner-created `ntfy-topic` file in the config folder.

The full `./check.sh` runs the session-supervisor tests on private tmux servers with fixture data
and local transport stubs.

### token-ledger

Measures how many tokens a project consumed across Claude Code and Codex. It builds the figures from
local transcripts (`~/.claude/projects`, `~/.codex/sessions`) and estimates the cost at API list
prices. The ledger records provider, model, role and day, along with the run and step when
known. Historical transcripts keep their original roles and tracker references.

The report gives totals, the costliest beads with their Rounds, the trend by week, and the gaps. The
gaps include tools that leave no token records, sessions shared across projects, and an outdated
price table.

```text
/token-ledger provisiond
python3 -I skills/token-ledger/scripts/token_ledger.py --project provisiond --since 2026-10-22
```

It reads files only, and on about 60k calls it took 22 seconds. Prices live in
`scripts/prices.json`, with their date and sources; a model missing there is reported as unpriced,
never guessed. Cache reads are usually over 90% of tokens but a much smaller share of the cost.

### pdf-to-kindle-epub

Rebuilds a book PDF into a reflowable EPUB for a Kindle or another e-reader. calibre's PDF input
and `pdftohtml` both emit one block per printed line, so the book arrives cut mid-sentence; this
skill discards the line structure and rebuilds paragraphs from `pdftohtml -xml` geometry instead.
It handles:
- paragraphs from indents and short lines, with soft hyphens and hanging-indent lists rejoined;
- footnotes held until the paragraph they interrupt ends;
- headings chosen by type size, wired into a real table of contents;
- tables rendered as images, and code kept preformatted.

```text
/pdf-to-kindle-epub convert ~/Downloads/book.pdf for my Kindle
python3 skills/pdf-to-kindle-epub/scripts/pdf2epub.py analyze book.pdf --work /tmp/bookbuild
```

Every conversion prints a self-check: words missing from the PDF's own text, and paragraphs ending
mid-sentence. On one 556-page book they read 0.05% and 3.4%. A scanned PDF with no text layer
needs OCR first. A Kindle does not open an EPUB copied over USB, so for that route convert it to
AZW3.

### galtland-architecture

Applies or reviews a Rust async architecture: platform-split crates (a
wasm-buildable core with transports, spawners, and storage injected) plus
channel-based actor/command concurrency — command enums whose variants carry
`oneshot` replies, a single event loop owning `!Sync` state, pending-id maps
bridging callback APIs to async/await, two-tier event fan-out with admission
control, and per-resource daemon actors with panic-safe lifecycles. Has an
apply mode and a review mode with a checklist.

Claude Code:

```text
/galtland-architecture design the concurrency for this daemon
/galtland-architecture review the architecture of this workspace
```

Codex:

```text
Use the galtland-architecture skill to review this project's crate layout and concurrency.
```

Best fit: designing or reviewing a Rust async/networked service, or wrapping an
event-driven / `!Sync` API (libp2p, FFI, GUI loop, device handle).

### galtland-code-style

Applies or reviews Rust code-style conventions: anyhow-based errors with
layered `Result`s and invariant-asserting context, enum-variant-path-prefixed
logging keyed by actionability, `XxxInfo` parameter objects, Client/daemon
naming pairs, scoped consts, module-granular import formatting, and
TODO/FIXME/`todo!()` discipline. Also knows which habits are legacy quirks not
to replicate.

Claude Code:

```text
/galtland-code-style review the style and error handling of this crate
/galtland-code-style write this actor in my usual conventions
```

Codex:

```text
Use the galtland-code-style skill to review this crate for convention conformance.
```

Best fit: writing Rust that should match these conventions, or reviewing a
crate for style, error handling, and logging quality.

## Shared tools

[Unit tools](scripts/units/) launch capped jobs, wait for results, prepare diffs, read
quota records and run decision panels. Existing callers can still use `launch-unit.sh`,
`wait.sh`, `make-diff.sh`, `codex-quota.py` and `decision-panel.py` under
`skills/fastlane/scripts/`. That directory contains compatibility links only.

## Archived

On 2026-12-14 the owner retired the delegation and review workflows. The five skills now live in [the archive](archive/skills/).

- `cfastlane`
- `fastlane`
- `delegate-to-manager`
- `multi-reviewer-loop`
- `multi-reviewer-loop-delegating-edits`

`drive`, `orchestrating-with-rb-lite`, `rb-lite-backlog-drain`, and
`testing-with-rb-lite` live under `archive/` with their ADRs, specs, and last drive
record. They are not installed and not gated; they grew too complex to keep honest,
and a replacement approach has not been decided.

`plan-to-beads-transfer`, `bead-polish-loop`, and `second-model-bead-audit` were
archived when the plan, polish, and audit pipeline was retired. No replacement
has been decided. See [the archive](archive/README.md).

## Install

```bash
curl -fsSL https://raw.githubusercontent.com/douglaz/skills/master/install.sh | bash
```

Or clone and run manually:

```bash
git clone https://github.com/douglaz/skills.git
cd skills
./install.sh
```

By default, `install.sh` clones this repo into
`~/.local/share/douglaz-skills` and installs skills into both
`~/.claude/skills` and Codex. Codex gets individual skill links under both
`${CODEX_HOME:-~/.codex}/skills` and `~/.agents/skills/douglaz-skills`. An upgrade replaces
the old collection link only when it points to this install's skills directory.
Use `--target claude` or
`--target codex` to install into only one tool.

Installation prunes stale managed links when their source disappears or a skill
directory loses its `SKILL.md`. Only directories with that file can be installed,
including by explicit request.

If a target skill path already exists as a plain directory instead of a
symlink, the installer now treats that as a conflict and exits non-zero after
reporting the partial install. When the directory looks like a copied skill
from this repo, rerun with `--migrate-existing` to rename it to
`<skill>.backup.<timestamp>` and replace it with a symlink.

Repository validation intentionally requires each frontmatter description to use one
single-paragraph `description: >-` block. Tau accepts more YAML scalar forms, but this
narrow authoring convention lets `install.test` enforce its 1,024-byte limit without a
runtime YAML dependency.

Some large workflows are split into exact-name companion skills so Tau can discover
the continuation through its normal skill loader without exposing a source filesystem
path. Their descriptions mark them as internal companions: load them only when the
owning or an explicitly compatible sibling workflow names them, not as standalone
workflow selectors. They remain model-loadable by exact name but are hidden from direct
user invocation. A selective install
automatically includes every required companion of the named skills. After updating the
shared clone, the installer also repairs direct missing companions beside already-managed
referring skills inside each selected target; it does not recursively add newly exposed
standalone workflows or copy an existing skill from one target to another.

One-time upgrade note: an installer process from before companion support cannot change
the code already running in its shell after `git pull`. If that old process performed a
selective update, run the same install command once more so the updated installer adds the
new companion links. Current installers re-exec updated bytes automatically.

Install specific skills:

```bash
./install.sh token-ledger
./install.sh --target claude agents-md
./install.sh --target codex complexity-reducer
./install.sh --target both voice-dna pr-with-codex-bot-review
```

## Uninstall

```bash
./install.sh --uninstall
./install.sh --target both --uninstall
./install.sh --target codex --uninstall
```

`--uninstall` removes installer-managed symlinks. It does not remove backup
directories created by `--migrate-existing`.

## Prerequisites

- [Claude Code](https://claude.com/claude-code) for Claude installation targets
- [OpenAI Codex CLI](https://github.com/openai/codex) for Codex installation targets
- `claude` and `jq` on `PATH` for the optional local pre-review in
  `pr-with-codex-bot-review`
- `git` and `jq` on `PATH` for `beads-jsonl-path`'s native JSONL commands
- GNU `timeout` with `--kill-after` support (named `timeout`, or `gtimeout` from
  Homebrew coreutils) for the optional local pre-review in `pr-with-codex-bot-review`
- `br` on `PATH` (tested with 0.7.4 and requiring the `br.vcs-export-status.v2`
  schema for `vcs-status --json`) and a repository with a tracked Beads export for
  `beads-jsonl-path`
- `gh` authenticated for `pr-with-codex-bot-review`
- [gstack](https://github.com/garrytan/gstack) with its `browse` skill built
  (`gstack/browse/dist/browse` under one of the skills roots, or `BROWSE_BIN`)
  for `flight-search`; the headless daemon renders Google Flights
- `google-chrome` (or Chromium via `CHROME_BIN`), a desktop session to show its
  window, `node`, and `playwright-core` (found via `require`, or from gstack's
  bundled copy) for `copa-booking`; `node` is also needed by `./check.sh`,
  which runs `copa-booking`'s offline test
- `nix` with flakes, KVM (`/dev/kvm`), `systemd-run --user`, `ssh`, `curl`,
  `flock`, `timeout` and `node` 22 or newer for `browser-vm`, plus `setsid` for
  the pinned Captcha Assist build. Its offline test in `./check.sh` needs `bash`,
  `node`, `curl`, `ssh`, `ssh-keygen`, `flock`, `timeout`, `setsid` and `python3`
- `python3`, poppler's `pdftohtml`, `pdftoppm` and `pdftotext`, and calibre's
  `ebook-convert` for `pdf-to-kindle-epub`; ImageMagick's `magick` is optional
  and shrinks images. Its offline test in `./check.sh` needs only `python3`
- `codex` and `claude` on `PATH`, `systemd-run --user`, GNU `timeout`, `date`,
  `df`, `readlink` and `flock` for the shared decision panel launcher
- `tmux`, `ssh` to the fleet machines, and `python3` for `session-supervisor`.
  The watchdog and standby also use `flock`, `curl` for alerts, and `systemd-run --user`
  when started through the launcher.

## License

MIT
