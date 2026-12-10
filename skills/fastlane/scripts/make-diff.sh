#!/usr/bin/env bash
# make-diff.sh WORKTREE BASE OUT_FILE
#
# Write the candidate's staged bytes relative to BASE into OUT_FILE without changing the real index.
# Include tracked worktree changes and untracked files that Git does not ignore.
# Prints the line count and sha256. Re-run it before committing: the sha must match the one the
# reviewers read.
set -euo pipefail
[ $# -eq 3 ] || { echo "usage: $0 WORKTREE BASE OUT_FILE" >&2; exit 2; }
WT=$1 OUT=$3
BASE=$(git -C "$WT" rev-parse --verify --quiet --end-of-options "$2^{commit}") || { echo "no commit $2" >&2; exit 2; }

# First let Git normalize worktree bytes with the candidate's staging attributes. Keep the index and
# newly written blobs in scratch so generating a patch leaves the real index and object store alone.
real_index=$(git -C "$WT" rev-parse --path-format=absolute --git-path index)
real_objects=$(git -C "$WT" rev-parse --path-format=absolute --git-path objects)
object_format=$(git -C "$WT" rev-parse --show-object-format)
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
export GIT_INDEX_FILE="$scratch/index" GIT_OBJECT_DIRECTORY="$scratch/objects"
mkdir -p "$GIT_OBJECT_DIRECTORY/info"
printf '%s\n' "$real_objects" > "$GIT_OBJECT_DIRECTORY/info/alternates"
if [ -f "$real_index" ]; then
  cp -- "$real_index" "$GIT_INDEX_FILE"
fi
stage=(git -C "$WT" -c core.splitIndex=false)
"${stage[@]}" add -u
"${stage[@]}" ls-files --others --exclude-standard -z > "$scratch/untracked"
# Git lists an embedded, untracked repository as a directory. Close's tree check rejects a
# gitlink for it unless the candidate has explicitly added it to the index for review.
while IFS= read -r -d '' file; do
  [[ $file == */ ]] || printf '%s\0' "$file"
done < "$scratch/untracked" > "$scratch/files"
if [ -s "$scratch/files" ]; then
  "${stage[@]}" --literal-pathspecs add --pathspec-from-file="$scratch/files" --pathspec-file-nul
fi
tree=$("${stage[@]}" write-tree)

# Render stored blobs without inheriting the worktree's index, configuration or local attributes.
display=(env -u GIT_COMMON_DIR -u GIT_WORK_TREE -u GIT_CONFIG_COUNT -u GIT_CONFIG_PARAMETERS -u GIT_DIFF_OPTS
  GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_ATTR_NOSYSTEM=1
  GIT_INDEX_FILE="$scratch/display-index" git --git-dir="$scratch/display"
  -c core.attributesFile=/dev/null -c core.bigFileThreshold=9223372036854775807)
"${display[@]}" init --quiet --bare --template= --object-format="$object_format"
diff_flags=(--binary --no-ext-diff --no-textconv --no-color --default-prefix
  --no-relative --ignore-submodules=none --submodule=short --unified=3)
"${display[@]}" --attr-source="$BASE" diff "${diff_flags[@]}" "$BASE" "$tree" -- > "$OUT"
echo "$OUT: $(wc -l < "$OUT") lines, sha256 $(sha256sum "$OUT" | cut -d' ' -f1)"
