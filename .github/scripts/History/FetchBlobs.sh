# usage: FetchBlobs.sh < COMMITS  downloads the file versions that the diffs of these commits need, in one request
# Scanners read git's output and can mistake a failed download for an empty diff, so nothing may stay missing.
set -euo pipefail
WorkPath="$(mktemp -d)"
trap 'rm -rf -- "$WorkPath"' EXIT
if [ "$(git config --default '' --get remote.origin.partialclonefilter)" != blob:none ]; then
  exit 0
fi
git diff-tree --stdin --root -r --no-renames --no-commit-id --raw --no-abbrev |
  awk '{ if ($1 != ":160000" && $3 !~ /^0+$/) print $3; if ($2 != "160000" && $4 !~ /^0+$/) print $4 }' |
  LC_ALL=C sort -u > "$WorkPath/Wanted"
GIT_NO_LAZY_FETCH=1 git cat-file --batch-check='%(objectname) %(objecttype)' < "$WorkPath/Wanted" |
  awk '$2 == "missing" { print $1 }' > "$WorkPath/Missing"
if [ -s "$WorkPath/Missing" ]; then
  git -c fetch.negotiationAlgorithm=noop fetch --quiet --no-tags --no-write-fetch-head --recurse-submodules=no \
    --filter=blob:none --stdin origin < "$WorkPath/Missing"
fi
echo "Downloaded $(wc -l < "$WorkPath/Missing") file versions for the scan"
