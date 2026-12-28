set -euo pipefail
ArtifactName="${1:?}"
OutputRoot="${2:?}"
mapfile -t Candidates < <(
  gh api "repos/${GITHUB_REPOSITORY}/actions/artifacts?name=${ArtifactName}&per_page=100" --jq '
    [
      .artifacts[]
      | select(.expired | not)
      | select((.workflow_run.head_branch // "") | startswith("gh-readonly-queue/"))
      | select(.workflow_run.head_repository_id == .workflow_run.repository_id)
    ]
    | sort_by(.created_at)
    | reverse
    | .[:20][]
    | "\(.workflow_run.id) \(.workflow_run.head_sha)"
  '
)
for Candidate in "${Candidates[@]}"; do
  read -r RunId RunSha <<< "$Candidate"
  RunSource="$(gh api "repos/${GITHUB_REPOSITORY}/actions/runs/${RunId}" --jq '"\(.event) \(.path)"')"
  if [ "$RunSource" != "merge_group .github/workflows/MergeQueue.yml" ]; then
    continue
  fi
  Ancestry="$(gh api "repos/${GITHUB_REPOSITORY}/compare/${RunSha}...${GITHUB_SHA}?per_page=1" --jq .status)"
  if [ "$Ancestry" != "ahead" ] && [ "$Ancestry" != "identical" ]; then
    continue
  fi
  gh run download "$RunId" --repo "$GITHUB_REPOSITORY" --name "$ArtifactName" --dir "$OutputRoot"
  echo "${ArtifactName} can come from merge-group run ${RunId} at ancestor ${RunSha}" >> "$GITHUB_STEP_SUMMARY"
  exit 0
done
echo "No accepted ancestor recorded ${ArtifactName}; everything runs" >> "$GITHUB_STEP_SUMMARY"
