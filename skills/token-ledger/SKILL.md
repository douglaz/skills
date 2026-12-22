---
name: token-ledger
description: >-
  Report Claude Code and Codex project token use and estimated API list cost by period, provider,
  model, role, bead or Run. Use for reviewer costs, expensive work, project comparisons, "an
  accounting of tokens", "where did the tokens go?" or "if we used the API". Include milestone runs by step.
argument-hint: "<project> [--since YYYY-MM-DD] [--until YYYY-MM-DD] | --unmapped-top N [--projects-map FILE]"
---

# Token ledger

Every Claude Code and Codex call leaves exact token counts on disk. This skill turns those counts into
an answer the owner can act on. That means totals, where the tokens went, and an API-price estimate,
with the gaps stated.

## Run it

The default transcript sources are `.claude/projects` and `.codex/sessions` under the home directory.

```bash
python3 -I <skill-dir>/scripts/token_ledger.py --project NAME            # whole history
python3 -I <skill-dir>/scripts/token_ledger.py --project NAME --since 2026-10-22 --out /var/tmp/compressed/NAME-usage-week
python3 -I <skill-dir>/scripts/token_ledger.py --unmapped-top 20 --projects-map projects.tsv --since 7d
```

- On a machine without `/var/tmp/compressed`, put a custom `--out` under `/var/tmp` instead.
- `NAME` is matched, case-insensitively, against working directories and Claude project dir names. So
  `provisiond` picks up the repo, `/var/tmp/provisiond-*` and `/var/tmp/compressed/provisiond-*` panel
  folders and rloop Run dirs. A key that is a prefix of a sibling project also matches the sibling:
  `tau-web` matches `tau-web-rust`. Usually that is wanted. If it isn't, say so and pass a more exact
  key.
- **Repos are discovered, not assumed.**
  - Every project cwd, or a parent of one, that has `.rloop/runs` becomes a Run repo, so a spec repo
    and a code repo are both read.
  - Panel clones have `.beads` but never `.rloop`, which git ignores, so they never count as Run
    repos.
  - Check the `Run repos:` line at the top of `report.md`. If it's wrong, pass `--repo` once per repo.
- **Tracker ids are discovered too.** The id prefixes come from those repos' `.beads/issues.jsonl`, for
  example `pv` for provisiond and `tw` or `twr` for tau-web.
  - A match only counts when the tracker knows that id, so a path like `/var/tmp/provisiond-manager` is
    never read as one.
  - With no tracker, nothing is read as a tracker id unless you pass `--bead-re`. Runs then show as
    `no tracker id: <brief title>`.
  - `--bead-re` overrides the pattern.
- Output goes by default to `/var/tmp/compressed/NAME-usage/` when `/var/tmp/compressed` exists, and to
  `/var/tmp/NAME-usage/` otherwise:
  - `report.md`;
  - `ledger.csv`, one row per model call with an `effort` column. It uses the effort stated on the
    call or its Codex turn context. An empty field means the transcript did not state the effort.
  - `by_provider_model.csv`, `by_tier.csv`, `by_role.csv`, `by_day.csv`, `by_bead.csv`, `by_run.csv`
    and `by_attribution.csv`;
  - `runs.csv`, `assistant_sessions.csv` and `codex_maybe.csv`.
- **Unmapped directory and model-tier audit:** pass `--unmapped-top N` (or `--diagnose-unmapped`,
  shorthand for `--unmapped-top 20`) to scan all local transcripts without requiring `--project`.
  - Lists the top `N` unmapped working directories and rolled-up project slugs ranked by estimated
    API USD and call count, plus a model-tier mix table (`fable`, `opus`, `sonnet`, `haiku`, `mythos`,
    `astra`, `sol`, `gemini`, `grok`, `other`).
  - Pass `--projects-map FILE` (`projects.tsv`) and/or `--project NAME` to mark mapped projects.
    `projects.tsv` uses headerless `pattern<TAB>project` rows with ordered, case-insensitive literal
    substring matching (first match wins, `#` comments ignored; an exact `project<TAB>pattern`
    header reverses the columns).
  - `--since` and `--until` accept `YYYY-MM-DD`, ISO-8601 timestamps, or relative UTC durations
    (for example `7d`, `24h`) and reject invalid dates.
  - Home prefixes, usernames, hostnames, emails, IPv4/IPv6 addresses and secret tokens are masked or
    redacted before output, spreadsheet formula prefixes are neutralized in CSVs, and dangling
    transcript symlinks are skipped and reported in the gaps. Pass `--out DIR` to also write
    `unmapped_report.md`, `unmapped_dirs.csv`, `unmapped_slugs.csv` and `by_tier.csv`.
- It reads files only and makes no API calls. On about 60k calls it takes roughly 20 seconds.
- `scripts/token_ledger.test` is an offline check on synthetic transcripts. Run it after you change the
  script.

## Before you quote a cost: check the prices

`scripts/prices.json` holds list prices with an `as_of` date and its sources.

- **Stale prices:** if the date is more than about a month old, re-check the rates for the models that
  matter before quoting dollars. Use official pricing pages first, then aggregators.
- **Unpriced models:** the report lists their token counts and shows costs for priced usage only.
  Add a rate only when you can verify it from a source already cited in `prices.json`.
- **Updating:** edit `prices.json`, or pass `--prices FILE`, and re-run. A price change needs only a
  re-run, not a rescan.

Prices come from aggregators at least as often as from vendors, so say where the numbers came from.
Mention any line in `prices.json`'s `assumed` list that affects the total.

All history is priced at the `as_of` rates, so a price cut since then makes older work look cheaper
than it was billed. If the estimate matters, say so for the affected models, or price those weeks by
hand.

## Which calls belong to the project

- **Claude:** a call counts when its project dir name contains `NAME` as Claude encodes it, with every
  non-alphanumeric character turned into `-`. So `my_proj` matches `-home-u-p-my-proj`.
- **Codex:** a call counts when its session cwd contains `NAME`.
- **Mixed home dir:** sessions started in the encoded `$HOME` dir (for example `-home-<user>`) mix many
  projects. Such a session counts when at least half (`--assistant-share`) of the project paths its tool
  calls touch are `NAME`'s.
  - The report says how many mixed sessions it counted and how many it left out.
  - `--include-session ID` and `--exclude-session ID` fix the borderline ones.
  - Write dir names that start with `-` as `--mixed-dir=-home-<user>`, because argparse reads a bare
    `-home-<user>` as a flag.
- **Codex strays:** Historical cfastlane reviewers identified by a project packet can count from an outside cwd.
  Other outside sessions whose first prompt names the project appear in `codex_maybe.csv` for inspection.
- **Other layouts:** tool-call paths are matched by `--ref-re` (default `~/p`, `~/projects`,
  `/var/tmp`). Under `/var/tmp` it looks through `compressed/`, `fast/` and `rloop-units/` to the
  folder inside, so `/var/tmp/compressed/NAME-manager` counts as `NAME`. Override it for a differently
  organised machine.

## Roles and attribution

A Codex call inside a project folder containing `runs/log.md` gets the `run`
role. As with repository discovery, the path to that folder must match the project key.
The ledger records the folder name in `run` and the latest step started by the call's
timestamp in `step`. This follows resumed sessions across steps. Keep the launch history
in `~/.local/state/NAME/state.txt`. Without it, a single `unit-STEP` identifies the step.
Ambiguous or missing steps show as `unknown`. The run total still includes these calls.

For historical attribution, the ledger finds cfastlane `packet-*` records in matching
`*-manager` directories under `/var/tmp`, `/var/tmp/compressed` and `/var/tmp/fast`.
The worktree in a packet's `config.json` must match the project key.
Use `--cfastlane-root DIR` once per manager directory to choose a different search.

- The turn's `session/err` identifies the combined session. A review seat's `err` identifies its
  reviewer. If the seat log lacks an ID, the reviewer's first prompt can identify its launch brief
  and seat. If several launches shared a brief, the transcript's start time can distinguish them.
  Unresolved calls keep their existing roles.
- The report lists Neon answer file sizes in bytes, including reports with no token calls. The date
  filter applies to the file's UTC modification day. Answer sizes carry no token or cost estimate.
- The report's **Unmatched roles** section shows token counts for unclassified sessions and the
  `other (repo cwd)` fallback.

Other roles come from each session's first prompt and its location:
- rloop's own prompts mark the Manager, Implementer, Reviewer and Consultation adviser.
- A historical `manager-brief` prompt marks a delegate manager.
- `claude -p` outside the repo is a panel reader.
- Interactive sessions are the assistant, and their subagents are assistant subagents. For Claude, the
  transcript's `entrypoint` decides, by an explicit map in the script: `cli` is interactive and
  `sdk-cli` is `claude -p`.
  - Any other value is reported in the gaps, and its sessions are classified by their prompt alone,
    never by a Run's time window.
  - If one shows up, extend `INTERACTIVE_ENTRY` or `HEADLESS_ENTRY`.
- A Codex session is `assistant (codex)` when its `session_meta` carries an `originator` other than
  `codex_exec` and its `source` is not a subagent spawn.
  - Older rollouts with no `originator` can't be told apart, so they are classified by their prompt and
    location like any other call.
  - If one lands as `other (repo cwd)` and picks up Run spend it shouldn't have, say so, or pass
    `--exclude-session` for it.
- A Codex subagent takes its role and Run from the session that spawned it, following
  `parent_thread_id` up to the root. A child of an interactive session is `assistant subagent (codex)`.

A call reaches a Run, and through the Run its bead, in one of these ways, strongest first:
1. the Run's `session` file;
2. the session id in a Run's `.err`;
3. the Run path in the prompt;
4. the Run dir name;
5. last, the time window of a Run in the session's own repo, judged by each call's own timestamp. Only
   rloop roles can be attributed this way. When two Runs in that repo overlap at that moment, the call
   is left without a Run, even if its parent session's calls matched one.

When no Run matches, the bead comes from the first tracker id in the prompt or the dir name. Short
forms like `panel-abc56-r1`, meaning `<prefix>-abc.56`, count too.

Assistant main threads, Claude or Codex, never take a bead this way. One session spans many beads, and
labelling it by its first prompt once put two weeks of assistant work on a single bead. Assistant
threads are never matched to a Run by time window either, so their spend stays unattributed.

`by_attribution.csv` shows how much spend each method carried. A large time-window or unattributed
share is a caveat worth stating.

## Reporting to the owner

Lead with the answer in plain words, then keep it short:

1. **Totals by provider.** Give tokens and the API-cost estimate. Dollars can be added across
   providers. The `weight` column is a price-free ratio and can't be.
2. **Where it went.** Give the top roles and models. Keep historical role names when comparing older transcripts.
3. **The costliest beads, with their Rounds.** Beads that go back for more Rounds are where spend
   piles up.
4. **The trend by week.** Note when a role moved between providers.
5. **Caveats.** Include each gap the report lists that changes the picture.

**Volume versus cost.** Cache reads are usually over 90% of tokens but a much smaller share of cost. Don't
call something expensive from token counts alone.

## Known traps (why the script does what it does)

- **Transcript aliases:** paths that point to the same device and inode, including symlinks and
  hardlinks, are scanned once. Excluding a Claude session by any of its aliases also excludes its
  subagent transcripts.
- **Repeated Claude records:** one Claude message can appear in several records. The script keeps the
  last usage per `message.id`. Summing records double-counts.
- **Advisor iterations:** these are in `usage.iterations` and not in the top-level usage, so they get
  their own `[advisor]` rows.
- **Cache-write tiers:** writes are split into 5-minute and 1-hour tiers (`cache_creation`), and the
  1-hour tier costs more.
  - Writes without a tier split are priced at the 1-hour rate.
  - Fast-mode calls (`speed: fast`) are priced at `fast_multiplier`.
- **Codex input counts:** `input_tokens` includes the cached part. Calls over a model's
  `long_context.threshold` pay the long-context rate for the whole request.
- **Older rollouts:** older Codex rollouts have no per-call records, so per-call usage is the growth of
  the running total.
  - That fallback is only for files with no per-call records at all.
  - A copied or resumed rollout whose records were all duplicates must not fall back, or it would add
    its running totals a second time.
- **rloop's "tokens used N":** this line is uncached input plus output only. It understates real volume
  by an order of magnitude or more. Don't report it as spend.
- **Missing tools:** tools that leave no local token records, such as grok, are absent. Say so rather
  than estimating them.
- **Readers without transcripts:** `claude -p --no-session-persistence` writes no transcript, so those
  readers are absent too. Before reporting a project's reviewer spend, grep its panel and manager
  folders for the flag. If it's there, count the launches and say the ledger leaves them out.
- **Bad timestamps:** a call with a missing or malformed timestamp is left out and counted in the
  report's gaps, and a timestamp with no timezone is read as UTC.
- **Forked sessions:** a forked Claude session repeats message ids in another file. Each id counts
  once, in the first file whose session counts.
- **Other machines:** calls under a second home dir (for example `/home/<other-user>`) usually mean
  transcripts copied from another machine, so history from before the copy may be partial.
