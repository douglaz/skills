#!/usr/bin/env bash
# make-diff.sh WORKTREE BASE OUT_FILE
#
# Write everything the candidate changes relative to BASE into OUT_FILE: committed and uncommitted
# changes to tracked files, plus every untracked (not ignored) file as a new-file diff.
# Prints the line count and sha256. Re-run it before committing: the sha must match the one the
# reviewers read.
set -euo pipefail
[ $# -eq 3 ] || { echo "usage: $0 WORKTREE BASE OUT_FILE" >&2; exit 2; }
WT=$1 BASE=$2 OUT=$3
git -C "$WT" rev-parse --verify --quiet "$BASE^{commit}" >/dev/null || { echo "no commit $BASE" >&2; exit 2; }
info_attributes=$(git -C "$WT" rev-parse --path-format=absolute --git-path info/attributes)
if [ -s "$info_attributes" ]; then
  echo "cannot pin review attributes: $info_attributes overrides the base's attributes" >&2
  exit 2
fi

# Keep attribute-based binary decisions in the base and let Git detect binary content otherwise.
export GIT_ATTR_NOSYSTEM=1 GIT_ATTR_GLOBAL=/dev/null
git_config=(-c core.attributesFile=/dev/null -c core.bigFileThreshold=9223372036854775807)
while IFS= read -r -d '' key; do
  git_config+=(-c "$key=auto")
done < <(git -C "$WT" config --null --name-only --get-regexp '^diff\..*\.binary$')
diff_flags=(--binary --no-ext-diff --no-textconv --no-color --default-prefix
  --no-relative --ignore-submodules=none --submodule=short --unified=3)
review_diff() {
  git -C "$WT" "${git_config[@]}" --attr-source="$BASE" diff "${diff_flags[@]}" "$@"
}
review_diff "$BASE" -- > "$OUT"
while IFS= read -r -d '' f; do
  rc=0
  review_diff --no-index -- /dev/null "$f" >> "$OUT" || rc=$?
  [ "$rc" -le 1 ] || { echo "diff failed for $f" >&2; exit 1; }
done < <(git -C "$WT" ls-files --others --exclude-standard -z)
echo "$OUT: $(wc -l < "$OUT") lines, sha256 $(sha256sum "$OUT" | cut -d' ' -f1)"
