# usage: ScanVerified.sh SCANNER KEY RECORD OUTPUT [scanner arguments]
# The scanner's result for a commit depends only on the commit, the scanner and its arguments, except for
# whether a candidate secret still works. Commits are therefore scanned once, and every distinct candidate
# that any reachable commit ever produced is checked again in one commit that holds it.
set -euo pipefail
Scanner="${1:?}"
ScanKey="${2:?}"
RecordPath="${3:?}"
OutputPath="${4:?}"
shift 4
WorkPath="$(mktemp -d)"
trap 'rm -rf -- "$WorkPath"' EXIT
: > "$WorkPath/Findings"
: > "$WorkPath/FreshTips"
echo '{"Tips":[],"Candidates":[]}' > "$WorkPath/Known"
if [ -f "$RecordPath" ]; then
  jq --arg Key "$ScanKey" 'if .Version == 1 and .Key == $Key then {Tips, Candidates} else {Tips: [], Candidates: []} end' \
    "$RecordPath" > "$WorkPath/Known"
fi

Scan() {
  GIT_NO_LAZY_FETCH=1 "$Scanner" git file://. --trust-local-git-config --no-update --json --results=verified,unknown,unverified \
    "$@" > "$WorkPath/Raw" 2> "$WorkPath/Log" || { tail -n 5 "$WorkPath/Log" >&2; return 1; }
  if grep -q '"level":"error"' "$WorkPath/Log" || ! grep -q '"finished scanning"' "$WorkPath/Log"; then
    grep '"level":"error"' "$WorkPath/Log" | tail -n 5 >&2 || true
    echo "The scanner did not finish cleanly" >&2
    return 1
  fi
  jq -r 'select(.DetectorName) | [.DetectorName, ((.RawV2 // "") + "\u0000" + .Raw | @base64),
    (.Verified | tostring), .SourceMetadata.Data.Git.commit, .SourceMetadata.Data.Git.file,
    (.SourceMetadata.Data.Git.line // 0 | tostring)] | @tsv' "$WorkPath/Raw" |
    while IFS=$'\t' read -r Detector Raw Verified Commit FileName Line; do
      Id="$(printf '%s\n%s' "$Detector" "$Raw" | sha256sum | cut -d ' ' -f 1)"
      printf '%s\t%s\t%s\t%s\t%s\t%s\n' "$Id" "$Commit" "$Verified" "$Detector" "$FileName" "$Line"
    done >> "$WorkPath/Findings"
}

git rev-list --all HEAD | LC_ALL=C sort -u > "$WorkPath/Reachable"
git for-each-ref --format='%(objecttype) %(objectname) %(*objectname)' |
  awk '$1 == "commit" { print $2 } $1 == "tag" { print $3 }' > "$WorkPath/Tips"
git rev-parse HEAD >> "$WorkPath/Tips"
LC_ALL=C sort -u -o "$WorkPath/Tips" "$WorkPath/Tips"
jq -r '.Tips[]' "$WorkPath/Known" | LC_ALL=C sort -u | LC_ALL=C comm -12 - "$WorkPath/Reachable" > "$WorkPath/Scanned"

if [ -s "$WorkPath/Scanned" ]; then
  sed 's/^/^/' "$WorkPath/Scanned" | git rev-list --all HEAD --stdin | LC_ALL=C sort > "$WorkPath/Fresh"
  LC_ALL=C comm -12 "$WorkPath/Tips" "$WorkPath/Fresh" > "$WorkPath/FreshTips"
  bash "$(dirname "$0")/FetchBlobs.sh" < "$WorkPath/Fresh"
  while IFS= read -r Tip; do
    grep -qx "$Tip" "$WorkPath/Fresh" || continue
    mapfile -t Known < "$WorkPath/Scanned"
    if Base="$(git merge-base "$Tip" "${Known[@]}")"; then
      Scan --since-commit "$Base" --branch "$Tip" "$@"
    else
      Scan --branch "$Tip" "$@"
    fi
    git rev-list "$Tip" | LC_ALL=C sort | LC_ALL=C comm -13 - "$WorkPath/Fresh" > "$WorkPath/Left"
    mv "$WorkPath/Left" "$WorkPath/Fresh"
  done < "$WorkPath/FreshTips"
  test ! -s "$WorkPath/Fresh"
else
  Scan "$@"
fi
cut -f 1,2 "$WorkPath/Findings" | LC_ALL=C sort -u > "$WorkPath/New"

jq -r '.Candidates[] | .Id as $Id | .Commits[] | [$Id, .] | @tsv' "$WorkPath/Known" | LC_ALL=C sort -u > "$WorkPath/Old"
cut -f 1 "$WorkPath/New" | LC_ALL=C sort -u > "$WorkPath/Checked"
awk -F '\t' 'FILENAME == ARGV[1] { Reach[$1]; next } FILENAME == ARGV[2] { Done[$1]; next }
  ($2 in Reach) && !($1 in Done) { Holds[$2] = Holds[$2] $1 " "; Open[$1] }
  END {
    for (;;) {
      Best = 0
      for (Commit in Holds) {
        Count = split(Holds[Commit], Ids, " "); Gain = 0
        for (Index = 1; Index <= Count; Index++) Gain += (Ids[Index] in Open)
        if (Gain > Best || (Gain == Best && Gain && Commit < Pick)) { Best = Gain; Pick = Commit }
      }
      if (!Best) exit
      print Pick
      Count = split(Holds[Pick], Ids, " ")
      for (Index = 1; Index <= Count; Index++) delete Open[Ids[Index]]
    }
  }' "$WorkPath/Reachable" "$WorkPath/Checked" "$WorkPath/Old" > "$WorkPath/Again"
bash "$(dirname "$0")/FetchBlobs.sh" < "$WorkPath/Again"
while IFS= read -r Commit; do
  if Parent="$(git rev-parse --verify --quiet "${Commit}^1")"; then
    Scan --since-commit "$Parent" --branch "$Commit" --max-depth 1 "$@"
  else
    Scan --branch "$Commit" "$@"
  fi
done < "$WorkPath/Again"

awk -F '\t' 'FILENAME == ARGV[1] { Reach[$1]; next } ($2 in Reach)' "$WorkPath/Reachable" "$WorkPath/Old" |
  LC_ALL=C sort -u - "$WorkPath/New" > "$WorkPath/All"
cut -f 1 "$WorkPath/All" | LC_ALL=C sort -u > "$WorkPath/Expected"
cut -f 1 "$WorkPath/Findings" | LC_ALL=C sort -u > "$WorkPath/Seen"
if [ -n "$(LC_ALL=C comm -23 "$WorkPath/Expected" "$WorkPath/Seen")" ]; then
  echo "A recorded candidate was not checked again; scanning everything" >&2
  rm -rf -- "$WorkPath"
  exec bash "$0" "$Scanner" "$ScanKey" /dev/null "$OutputPath" "$@"
fi
awk -F '\t' '$3 == "true" { print "Found verified " $4 " secret in commit " $2 " file " $5 " line " $6 }' \
  "$WorkPath/Findings" | LC_ALL=C sort -u
mkdir -p "$(dirname "$OutputPath")"
jq -n --arg Key "$ScanKey" --rawfile Tips "$WorkPath/Tips" --rawfile All "$WorkPath/All" '
  {Version: 1, Key: $Key, Tips: ($Tips | split("\n") | map(select(length > 0))),
   Candidates: ($All | split("\n") | map(select(length > 0) | split("\t"))
     | group_by(.[0]) | map({Id: .[0][0], Commits: map(.[1])}))}' > "$OutputPath"
echo "$(wc -l < "$WorkPath/Expected") candidates checked, $(wc -l < "$WorkPath/Again") commits rescanned, $(wc -l < "$WorkPath/FreshTips") changed tips"
