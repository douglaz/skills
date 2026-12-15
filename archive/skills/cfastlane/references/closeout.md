# Close a packet on GitHub

The assistant runs these commands after the reviewed commit, a successful live test and the
return to tests in cfastlane step 6. Use the installed scripts from cfastlane (`C` below) and
fastlane (`F`). Keep the packet outside both the main and packet checkouts so the unit logs stay
available during cleanup.

```bash
"$C/closeout.py" "$PKT" open
"$F/wait.sh" 3300 /printed/gate-directory /printed/watch-directory
"$C/closeout.py" "$PKT" land
"$C/closeout.py" "$PKT" file
```

Omit the gate directory from the wait when the packet has no gate command. Read the gate's
`exit` and `out` and the watch result before asking to land. Handle a failing gate, bot findings
or a moved head using the project's usual review procedure. Call `land` after the project's
merge decision. Quote the verdict, tip and observation window from the saved `gate-PR.json`.
When the project requires a post-merge gate, pass it as the after-merge command or run it before
filing. Apply [fastlane's filing rule](../../fastlane/SKILL.md#file-follow-ups) at the confirmed base
before running `file`.

## Configuration

`config.json` retains its existing `name` and `worktree` fields. The closing commands accept these
optional fields. Packets can keep using their existing manual procedure with the same configuration.
The automated path can push from a fork to its upstream. When the receiving repository is
itself a fork, use the manual procedure to choose and watch the exact PR.

| Key | Format and default |
| --- | --- |
| `forge_repo` | Canonical GitHub `OWNER/REPO` that receives the PR. Defaults to the repository resolved by `gh repo view` in the packet checkout. Use the same GitHub host configuration as `gate-and-merge`. |
| `base_branch` | Target branch. Defaults to the receiving repository's default branch. The feature and tracker branches are pushed to `origin`. |
| `gate_command` | Command argument array, such as `["./check.sh"]`. With this key absent, the command starts the bot watch and leaves project gate evidence to the assistant. |
| `gate_path_drop` | Regular expression matched against each entry in the caller's PATH. Matching entries are removed inside the gate unit. Leave unset to use the launcher's normal PATH. |
| `after_merge_command` | Command argument array, such as `["./check.sh"]`. Runs in the main checkout on the confirmed base after cleanup. With this key absent, run any project-required post-merge gate by hand. |

Write `pr-body.md` in the packet, alongside the `commit-subject.txt` used by `close.py`. If
`commit-check.json` is present, it must name the packet worktree. Put the eligible follow-ups in
`followups.md` using the fastlane format.

## Command results

- **`open`** starts from the clean branch at `candidate`. It fetches the upstream base. If the base
  moved, it rebases in a temporary worktree and checks the result against the original patch applied
  to the new base. After the proof and any range check, it rebases the packet branch with Git and
  verifies the resulting tree before pushing. It refuses collisions with ignored files and asks Git
  to abort a failed packet rebase. If a hook changes the result after Git finishes rebasing, `open`
  refuses to push and leaves the checkout for inspection. It refuses a default-branch push and
  reports an existing open PR for the same head and target. A PR for that branch with another tip
  or target needs the assistant's attention.
  The two lines of `pr` hold the PR number and full tip. `closeout.json` records the stage and unit
  directories. If publishing or unit launch fails, inspect the printed reason and the records.
  Running `open` again at the same base can reuse the matching PR and any unit whose launch was
  recorded. If a launch wrote a unit name but returned an error, inspect that unit before retrying.
  If the upstream base moved after opening began, return to the project's review and rebase
  procedure. The gate and watch each use their own checkout at the recorded tip.
- **`land [--wait SECONDS]`** requires a passing configured gate and bot admission for the recorded
  tip. For linked worktrees it checks that the main checkout is clean on the base and that the
  packet checkout is clean at the tip. A locked worktree, initialized submodules or ignored files
  can block removal, so those conditions also stop the merge request. It
  runs `gate-and-merge` from the watch's ordinary clone so the main and packet checkouts remain in
  place until landing is confirmed. It saves the gate output even on refusal. A gate refusal or
  an exit-4 degraded case stays with the owning PR skill. When the forge merged the PR but the
  merge command failed during remote branch deletion, a rerun can confirm the merged PR using
  that request's saved gate admission. After an accepted merge request,
  `confirm-landing` checks the landed tree and refreshes the main checkout. If the queue outlasts
  the wait (600 seconds by default), rerun `land` to resume confirmation. After confirmation
  it removes the linked packet checkout, the packet branch and the two temporary clones, keeping
  the logs. If the packet branch moved or a worktree is using it, `land` keeps the branch, finishes
  the other cleanup steps, runs the after-merge command and exits nonzero. An after-merge failure
  leaves the main checkout on the confirmed base and returns the command's exit. Rerun `land` to
  rerun that command.
- **`file`** is a no-op for an empty or absent follow-up list. For a tracked Beads export it creates
  `chore/<name>-followups` from the confirmed base, calls fastlane's `file-followups.py`, commits
  only the tracked export, compares the committed export to what the filer wrote, and opens a
  PR referencing the source PR. It leaves the main checkout
  on the tracker branch after publication. If filing changes nothing, it returns to the base and
  removes the empty branch. If the base moved, re-evaluate against the new base before filing.
  A failure after branching leaves the tracker branch for inspection and recovery, with any
  completed writes there. Carry the tracker PR through the project's PR workflow.
