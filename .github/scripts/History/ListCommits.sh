# usage: ListCommits.sh KEY RECORD OUTPUT  lists commits of HEAD that no accepted ancestor scanned with this key
set -euo pipefail
ScanKey="${1:?}"
RecordPath="${2:?}"
OutputPath="${3:?}"
Tip=""
if [ -f "$RecordPath" ]; then
  Tip="$(jq -r --arg Key "$ScanKey" '
    select(.Version == 1 and .Key == $Key) | .Tip | select(test("^[0-9a-f]{40}$"))
  ' "$RecordPath")"
fi
if [ -n "$Tip" ] && git merge-base --is-ancestor "$Tip" HEAD; then
  git rev-list HEAD --not "$Tip" | LC_ALL=C sort > "$OutputPath"
  echo "$(wc -l < "$OutputPath") commits follow the scanned ancestor ${Tip}"
else
  git rev-list HEAD | LC_ALL=C sort > "$OutputPath"
  echo "No usable scan record; all $(wc -l < "$OutputPath") commits need a scan"
  test -s "$OutputPath"
fi
