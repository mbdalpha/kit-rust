# Queue history records

## Behavior

Gitleaks and TruffleHog no longer read the complete history again for each merge-group candidate.
They scan the commits that no accepted ancestor candidate scanned.

`Gitleaks` publishes `GitleaksRecord` after every shard passed. The record names the scanned commit.
A later candidate scans the commits that this commit cannot reach.
Each TruffleHog worker publishes `SecretRecord-<group>`. The record names every scanned branch tip and the commits that hold a detected candidate.
A later worker scans the new commits, then scans each recorded commit with a candidate again.
A secret that was inactive before is therefore verified again on every candidate.

A job uses a record only in these conditions:

- The job runs for a merge group. Manual audits scan everything.
- The record comes from a merge-group run of `MergeQueue.yml` in this repository.
- The commit of that run is an ancestor of the candidate.
- The scanner version, the scanner settings, the scan scripts and `MergeQueue.yml` are unchanged.

In all other cases the job scans the complete history.
A pull request run cannot publish a usable record, because its event and branch do not match.

The same change lets [test reuse](../QueueTestReuse.md) follow Python programs that a test starts.
`KitTrack.pth` starts a recorder in each Python child of a tracked test.
A module stays unusable when one started process does not report, or when it starts any other program.
If the plan can reuse every module, it still runs the smallest one to prove that the environment works.

## Limits

The first candidate after a change to a scanner input scans everything.
A new detector verdict for old content needs a scanner upgrade, which also changes the key.
Windows and macOS test shards do not record dependencies and run completely.
