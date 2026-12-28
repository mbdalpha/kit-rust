# usage: ScanCommits.sh SCANNER CONFIG COMMITS  scans exactly the listed commits with Gitleaks
set -euo pipefail
Scanner="${1:?}"
ConfigPath="${2:?}"
mapfile -t Commits < "${3:?}"
bash "$(dirname "$0")/FetchBlobs.sh" < "$3"
LogPath="$(mktemp)"
trap 'rm -f -- "$LogPath"' EXIT
for ((Start=0; Start<${#Commits[@]}; Start+=512)); do
  GIT_NO_LAZY_FETCH=1 "$Scanner" git \
    --config "$ConfigPath" \
    --log-opts="--full-history --diff-filter=tuxdb --no-walk=unsorted ${Commits[*]:Start:512}" \
    --no-color --redact --verbose . 2>&1 | tee "$LogPath"
  if grep -qE '(^| )(ERR|FTL) ' "$LogPath"; then
    echo "::error::The scanner reported an error, so its result cannot be trusted"
    exit 1
  fi
done
