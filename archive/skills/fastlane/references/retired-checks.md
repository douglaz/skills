# Retired checks

These excerpts used the fixtures in the former test suite. The shared tests now run from `scripts/units/`.

## fastlane.test

````bash
check "the fixed review template carries the same exception" \
  'grep -qx -- "\`~/.claude\` (except the installed skills in \`~/.claude/skills\`), \`~/.codex\`, \`~/.grok\`, \`~/.gemini\`." "$HERE/../references/prompts.md"' "$(grep -n -- "~/.gemini" "$HERE/../references/prompts.md")"
# --- combined packet integration with the real shared launcher and wait ------------------------
new_fix
mkdir -p "$FIX/packet" "$FIX/wt"
: > "$FIX/packet/waits"; echo task > "$FIX/packet/task.md"
git -C "$FIX/wt" init -q
git -C "$FIX/wt" -c user.name=t -c user.email=t@t commit -q --allow-empty -m base
printf '{"name":"packet","worktree":"%s"}\n' "$FIX/wt" > "$FIX/packet/config.json"
echo 1767225600 > "$FIX/clock"
env FASTLANE_MANAGER=coordinator "$HERE/../../cfastlane/scripts/session.sh" "$FIX/packet" > "$FIX/session.out" 2>&1; rc=$?
check "a combined session finds its packet wait record and is kind other" \
  '[ "$rc" = 0 ] && grep -q "^coordinator | cfl-packet-s1 | $FIX/packet/turns/1/session/exit |" "$FIX/packet/waits" && [ "$(cat "$FIX/packet/turns/1/session/kind")" = other ]' "rc $rc: $(cat "$FIX/session.out")"
check "the submitted combined session command carries its deadline" \
  'grep -q "timeout 21600 .*This turn is stopped at 2026-01-01T06:00:00Z" "$FIX/runs"' "$(cat "$FIX/session.out")"
echo 'success exited 0' > "$FIX/packet/turns/1/session/exit"
"$WS" 0 "$FIX/packet/turns/1/session" > "$FIX/wait.out" 2>&1; rc=$?
check "wait.sh consumes a combined session exit and clears its packet record" \
  '[ "$rc" = 0 ] && [ ! -s "$FIX/packet/waits" ]' "rc $rc: $(cat "$FIX/wait.out")"
"$LU" --kind live packet-live "$FIX/packet/live" -- /bin/true > "$FIX/launch.out" 2>&1
"$LU" --kind deploy packet-deploy "$FIX/packet/deploy" -- /bin/true > "$FIX/launch.out" 2>&1; rc=$?
check "packet-root live unit blocks deployment through the same busy check" \
  '[ "$rc" = 3 ] && grep -q "live unit packet-live is active" "$FIX/launch.out"' "rc $rc: $(cat "$FIX/launch.out")"

# --- the implementer prompt ---------------------------------------------------------------------
new_fix
echo task > "$FIX/lane/i1/task.md"
echo 1767225600 > "$FIX/clock"  # 2026-01-01T00:00:00Z
echo 30 > "$FIX/launch-delay"
(cd "$FIX/lane" && "$HERE/implement.sh" "$FIX/lane" i1/task.md i1/impl fl-i1-impl) > "$FIX/launch.out" 2>&1; rc=$?
check "the implementer reads the skill with the shared stopping and handoff rules" \
  '[ "$rc" = 0 ] && grep -Fq "Read $HERE/../SKILL.md in full and follow its implementer rules." "$FIX/runs" &&
   grep -Fq "[task template](references/prompts.md#task-file-intaskmd)" "$HERE/../SKILL.md" &&
   grep -Fq "leave something undone only for a named obstacle" "$HERE/../references/prompts.md"' "rc $rc: $(cat "$FIX/launch.out")"
check "a named obstacle explains why each attempt failed" \
  'grep -Fq "each attempt failed, something reserved for the manager or the owner" "$HERE/../references/prompts.md"' ""
check "the implementer runs named checks in full while other tests are suspended" \
  'grep -q "Run every check the task names as required, in full, including its tests. That is never a reason to stop. Other tests are suspended" "$FIX/runs" &&
   grep -q "For standalone builds, compile only what the task says gets deployed" "$FIX/runs"' "rc $rc: $(cat "$FIX/launch.out")"
CODEX_RUN=$(sed -n 1p "$FIX/runs")
check "by default the implementer is codex sol at effort high" \
  '[[ "$CODEX_RUN" == *"codex exec --dangerously-bypass-approvals-and-sandbox -m gpt-6.2-sol -c model_reasoning_effort=high"* && "$CODEX_RUN" != *"claude -p"* ]]' "$CODEX_RUN"
for engine in claude-opus CLAUDE codex2; do
  runs_before=$(wc -l < "$FIX/runs")
  (cd "$FIX/lane" && env FASTLANE_IMPL_ENGINE=$engine "$HERE/implement.sh" "$FIX/lane" i1/task.md "i1/impl-$engine" "fl-i1-$engine") > "$FIX/launch.out" 2>&1; rc=$?
  check "an unknown implementer engine ($engine) is refused and starts nothing" \
    '[ "$rc" = 2 ] && grep -q "FASTLANE_IMPL_ENGINE must be codex or claude" "$FIX/launch.out" && [ "$(wc -l < "$FIX/runs")" = "$runs_before" ] && [ ! -e "$FIX/lane/i1/impl-$engine" ]' "rc $rc: $(cat "$FIX/launch.out")"
done
mkdir -p "$WORK/codex-path"
(cd "$FIX/lane" && env PATH="$WORK/codex-path:$PATH" FASTLANE_ARGV_LOG="$FIX/claude-argv" \
  FASTLANE_IMPL_ENGINE=claude FASTLANE_TESTS=on "$HERE/implement.sh" "$FIX/lane" i1/task.md i1/impl-claude fl-i1-claude 900) > "$FIX/launch.out" 2>&1; rc=$?
CLAUDE_RUN=$(tail -n 1 "$FIX/runs")
check "FASTLANE_IMPL_ENGINE=claude runs Opus at effort high in the same capped unit" \
  '[ "$rc" = 0 ] && [[ "$CLAUDE_RUN" == *"--unit=fl-i1-claude "*"--working-directory=$FIX/lane "*"MemoryMax=16G -p MemorySwapMax=0 -p OOMPolicy=continue -p StandardInput=null -p StandardOutput=file:$FIX/lane/i1/impl-claude/answer.md -p StandardError=file:$FIX/lane/i1/impl-claude/err"* ]] &&
   [[ "$CLAUDE_RUN" == *" -u CLAUDE_CODE_AUTO_COMPACT_WINDOW BASH_MAX_TIMEOUT_MS=3600000 "*"timeout 900 "*"claude -p Read the task file $FIX/lane/i1/task.md"*" --model claude-opus-5-5 --effort high --dangerously-skip-permissions --strict-mcp-config --mcp-config"* ]]' "rc $rc: $CLAUDE_RUN"
claude_command=
if [[ -s "$FIX/claude-argv" ]] && mapfile -d '' -t launch_argv < "$FIX/claude-argv"; then
  for ((arg = 0; arg + 2 < ${#launch_argv[@]}; arg++)); do
    if [[ ${launch_argv[arg]} == */timeout && ${launch_argv[arg + 1]} == 900 ]]; then
      claude_command=${launch_argv[arg + 2]}
      break
    fi
  done
fi
check "the Claude implementer uses Claude with a codex-named PATH entry and keeps its transcript and long-session cache" \
  '[[ "${claude_command##*/}" == claude && "$CLAUDE_RUN" != *"--no-session-persistence"* && "$CLAUDE_RUN" != *"CLAUDE_CODE_PROMPT_CACHE_TTL"* ]]' "$CLAUDE_RUN"
check "the Claude implementer gets the same prompt, tests-back line included" \
  '[[ "$CLAUDE_RUN" == *"Tests are back: run, fix, edit or add tests only as the task file says."*"Read $HERE/../SKILL.md in full and follow its implementer rules."* ]]' "$CLAUDE_RUN"
check "the skill tells Claude to follow the project's AGENTS.md" \
  'grep -Fq "On Claude, read and follow every \`AGENTS.md\` from the" "$HERE/../SKILL.md" &&
   grep -Fq "repository root down to the working directory." "$HERE/../SKILL.md"' "$CLAUDE_RUN"
for engine in codex claude; do
  for mode in default empty repair; do
    new_fix
    echo task > "$FIX/lane/i1/task.md"
    effort=high; repair_switch=()
    case $mode in
      empty) repair_switch=(FASTLANE_REPAIR_XHIGH=) ;;
      repair) effort=xhigh; repair_switch=(FASTLANE_REPAIR_XHIGH=1) ;;
    esac
    env FASTLANE_FIXTURE_MODEL="$WORK/bin/$engine" FASTLANE_IMPL_ARGV_LOG="$FIX/impl-argv" \
      FASTLANE_IMPL_ENGINE="$engine" "${repair_switch[@]}" \
      "$HERE/implement.sh" "$FIX/lane" "$FIX/lane/i1/task.md" "$FIX/lane/i1/impl" fl-i1-effort > "$FIX/launch.out" 2>&1; rc=$?
    case $engine in
      codex) option=-c; expected="model_reasoning_effort=$effort" ;;
      claude) option=--effort; expected=$effort ;;
    esac
    check "$engine implementer passes $effort for $mode effort" \
      '[ "$rc" = 0 ] && grep -A1 -Fx -- "$option" "$FIX/impl-argv" | grep -Fxq -- "$expected"' "rc $rc: $(cat "$FIX/launch.out")"
    check "$engine implementer records $effort for $mode effort" \
      '[ "$rc" = 0 ] && grep -Fxq "$effort" "$FIX/lane/i1/impl/effort"' "rc $rc: $(cat "$FIX/launch.out")"
  done
done
new_fix
echo task > "$FIX/lane/i1/task.md"
env FASTLANE_REPAIR_XHIGH=yes "$HERE/implement.sh" "$FIX/lane" "$FIX/lane/i1/task.md" "$FIX/lane/i1/impl" fl-i1-effort > "$FIX/launch.out" 2>&1; rc=$?
check "the implementer refuses a bad repair effort value without starting a unit" \
  '[ "$rc" = 2 ] && grep -qF "must be unset, empty or 1" "$FIX/launch.out" &&
   [ ! -s "$FIX/runs" ] && [ ! -e "$FIX/lane/i1/impl" ]' "rc $rc: $(cat "$FIX/launch.out")"
check "the codex implementer sees a deadline two hours after launch, including time waiting on the lane lock" \
  '[[ "$CODEX_RUN" == *"timeout 7200 "*"This turn is stopped at 2026-01-01T02:00:30Z, 7200 seconds after it started"* ]]' "$CODEX_RUN"
check "the Claude implementer sees a deadline from its override after the next launch" \
  '[[ "$CLAUDE_RUN" == *"timeout 900 "*"This turn is stopped at 2026-01-01T00:16:30Z, 900 seconds after it started"* ]]' "$CLAUDE_RUN"
for run in "$CODEX_RUN" "$CLAUDE_RUN"; do
  check "the implementer keeps the work and authority boundaries and names the lane's problem log" \
    '[[ "$run" == *"Work only in $FIX/lane. Do not commit, push, deploy, change branches, stash, reset, or write any issue tracker."* &&
       "$run" == *"The lane'"'"'s problem log is $FIX/lane/problems.md, which you may write outside the worktree."* ]]' "$run"
  check "the implementer sees the backstop and time-limit handoff rules" \
    '[[ "$run" == *"(\`date -u\` gives the time). The limit is a backstop sized for the whole task: use the time you need. If you will not finish, write the partial handoff before then; a time-limit stop is resumed."* ]]' "$run"
done
check "the manager brief uses the lane caps and the Opus fallback uses its wait procedure" \
  'grep -Fq "For fastlane and cfastlane, use" "$HERE/../../delegate-to-manager/references/manager-brief-template.md" &&
   grep -Fq "section 7 for Sol resumes and section 2 for Opus relays" "$HERE/../SKILL.md" &&
   grep -Fq "#4-watching-long-jobs" "$HERE/../SKILL.md"' ""
check "fresh Sol manager checks use section 7's current model and effort" \
  'manager=$HERE/../../delegate-to-manager
   grep -Fq "For a new check, use the model and effort flags from [section 7](../SKILL.md#7-a-sol-manager)" "$manager/references/sol-manager-check.md" &&
   grep -Fq -- "-m gpt-6.2-sol -c model_reasoning_effort=high" "$manager/SKILL.md"' ""
check "the manager brief and relay preserve fastlane batching" \
  'grep -Fq "In fastlane, batch the calls" "$HERE/../../delegate-to-manager/references/manager-brief-template.md" &&
   grep -Fq "In fastlane, relay the manager" "$HERE/../../delegate-to-manager/SKILL.md"' ""
check "manager brief guidance requires task-boundary upkeep and keeps size advisory" \
  'manager=$HERE/../../delegate-to-manager
   brief=$manager/references/manager-brief-template.md
   grep -Fq "At a task boundary, before spawning or resuming the manager for the next task, move finished" "$manager/SKILL.md" &&
   grep -Fq "packet and stage notes from the brief to \`brief-log.md\`" "$manager/SKILL.md" &&
   grep -Fq "At a task boundary, before spawning or resuming the manager for the next task, the assistant" "$brief" &&
   grep -Fq "moves finished packet and stage notes from the brief to \`brief-log.md\`" "$brief" &&
   grep -Fq "Start or resume at any brief size." "$manager/SKILL.md" &&
   grep -Fq "Proceed at any brief size." "$brief" &&
   ! grep -Eiq "trimming is optional|trim the brief first|must trim (the )?brief|required to trim (the )?brief" "$manager/SKILL.md" "$brief"' ""
check "the fastlane manager records problems and continues without exposing secrets" \
  'brief=$HERE/../../delegate-to-manager/references/manager-brief-template.md; grep -Fq "In fastlane, if the environment breaks" "$brief" &&
   grep -Fq "append one line per problem to the lane" "$brief" &&
   grep -Fq "only the failure and omitting raw commands, output, credential contents, tokens, and other secrets." "$brief"' ""
check "the manager still reports and respects denied tool calls" \
  'grep -Fxq -- "- If a tool call is denied, report the whole command. Don'"'"'t work around it." "$HERE/../../delegate-to-manager/references/manager-brief-template.md"' ""
check "the fastlane assistant reads both problem channels at turn end" \
  'grep -Fq "The assistant reads \`problems.md\` and the readers" "$HERE/../SKILL.md" &&
   grep -Fq "\`PROBLEM:\` lines at each turn end." "$HERE/../SKILL.md"' ""

check "the live-test template names the smoke run and both time limits" \
  'template=$HERE/../references/live-test-template.md
   grep -Fxq "## Smoke run" "$template" &&
   grep -Fxq -- "- Allow at most 2 minutes for the smoke run." "$template" &&
   grep -Fxq -- "- Allow at most 20 minutes for the full journey under the optimize-then-halt rule." "$template"' ""
````

## review-fixtures.py

````python
loop = (skills / "multi-reviewer-loop/SKILL.md").read_text()
panel = (skills / "multi-reviewer-loop/references/reviewer-panel.md").read_text()
assert '"$FASTLANE_SCRIPTS/review.sh"' in loop
assert 'env FASTLANE_REVIEW_BASE="$REVIEW_BASE" "$FASTLANE_SCRIPTS/review.sh"' in panel
run_pass = loop.split("### 2. Run one review pass\n", 1)[1].split("\n### 3.", 1)[0]
assert ("return control" in run_pass and "pending" in run_pass
        and "do not edit the worktree" not in loop.lower()), (
    "the loop must return control with a pending pass and allow worktree edits during review"
)
loop_panel = panel.split("## Running a pass\n", 1)[1]
for command in ("codex review --base", "claude -p"):
    assert command not in loop and command not in loop_panel, command
description = loop.split("description: >-\n", 1)[1].split("\nargument-hint:", 1)[0]
assert "Suggest it proactively" not in description
assert "## Proactive suggestion" not in loop
assert 'There is no "too small to need this."' not in loop
assert '#the-inverted-skeptical-audit-brief' in loop
assert 'CODEX_CONTEXT_FLAGS=(-C / --skip-git-repo-check -c project_doc_max_bytes=0)' in panel
assert ('env "FASTLANE_REVIEW_MODE=${FASTLANE_REVIEW_MODE:-}" '
        '"$FASTLANE_SCRIPTS/review-mode.sh" "$PWD" "$DIFF_BASE"') in panel, (
            "the mode block forwards the validated shell setting to the detector"
        )
assert 'printf \'review mode: %s\\n\' "$REVIEW_MODE"' in panel
assert '"$FASTLANE_SCRIPTS/review-context.sh" "$PWD" "$DIFF_BASE" "$REVIEW_DIR/trusted-rules"' in panel
assert "CLAUDE_REVIEW_FLAGS=()" in panel
safe_flags = '--safe-mode --strict-mcp-config --mcp-config \'{"mcpServers":{}}\''
assert f"CLAUDE_REVIEW_FLAGS=({safe_flags})" in panel
assert f"PROBE_REVIEW_FLAGS=({safe_flags})" in panel
assert 'env FASTLANE_REVIEW_BASE=<base> scripts/review.sh' in (scripts.parent / "SKILL.md").read_text()
````

## review-guards.test

````python
    def prepare_packet(self):
        (self.packet / 'config.json').write_text(json.dumps({
            'name': 'fixture', 'worktree': str(self.repo), 'allowed_paths': ['candidate'],
        }))
        (self.packet / 'base').write_text(self.base + '\n')
        (self.packet / 'commit-subject.txt').write_text('fix(review): guard reader launches\n')
        (self.packet / 'commit-body.txt').write_text('Use the weekly quota at launch.\n')
        (self.repo / 'candidate').write_text('reviewed\n')
        diff = self.packet / 'diff.patch'
        self.run_command(SCRIPTS / 'make-diff.sh', self.repo, self.base, diff)
        digest = hashlib.sha256(diff.read_bytes()).hexdigest()
        source = (SCRIPTS.parent / 'references/prompts.md').read_text()
        template = source.split('## Review brief (', 1)[1].split('```markdown\n', 1)[1].split('\n```', 1)[0]
        header, report = template.split('\n## Report\n', 1)
        header = header.split('\n- (Re-review)', 1)[0].replace('<abs path>/iN/diff.patch', str(diff))
        self.brief.write_text(header.replace('<sha>', digest) + '\n\n## Report\n' + report + '\n')

    def test_at_the_guard_warns_for_both_codex_seats_and_records_quota(self):
        reading = self.write_quota(80)
        self.prepare_packet()
        result = self.run_command(CFASTLANE / 'review.sh', self.packet, 'opus', 'astra', 'sol')
        self.assert_started('fastlane-fixture-opus', 'fastlane-fixture-astra', 'fastlane-fixture-sol')
        self.assertIn(f'Codex weekly quota: {json.dumps(reading)}', result.stdout)
        self.assertIn(f'warning: Codex weekly quota at or above 80% for astra, sol: {json.dumps(reading)}',
                      result.stderr)
        self.assertEqual(json.loads((self.packet / 'review-launches.jsonl').read_text()).get('codex_quota'), reading)
        self.run_command(sys.executable, '-I', CFASTLANE / 'close.py', self.packet, 'check')
````
