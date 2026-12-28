# stands in for the scanner at its command boundary: reports every added "token=NAME" line of the selected commits
set -euo pipefail
Since="" Branch="--all" Depth=()
while [ "$#" -gt 0 ]; do
  case "$1" in
    --since-commit) Since="^$2"; shift ;;
    --branch) Branch="$2"; shift ;;
    --max-depth) Depth=(--max-count "$2"); shift ;;
    *) ;;
  esac
  shift
done
if [ -n "${BROKEN_SCANNER:-}" ]; then
  echo '{"level":"error","msg":"error running scan"}' >&2
  exit 0
fi
Heads=("$Branch")
[ "$Branch" != --all ] || Heads+=(HEAD)
git rev-list "${Depth[@]}" "${Heads[@]}" ${Since:+"$Since"} | tee -a "$SCAN_LOG" | while read -r Commit; do
  git show --first-parent --format= --unified=0 "$Commit" | sed -n 's/^+token=//p' | while read -r Name; do
    Alive=false
    [ "$Name" != "${LIVE_TOKEN:-}" ] || Alive=true
    jq -cn --arg Name "$Name" --arg Commit "$Commit" --argjson Alive "$Alive" '
      {DetectorName: "Fixture", Verified: $Alive, Raw: $Name,
       SourceMetadata: {Data: {Git: {commit: $Commit, file: "fixture", line: 1}}}}'
  done
done
echo '{"level":"info-0","msg":"finished scanning"}' >&2
