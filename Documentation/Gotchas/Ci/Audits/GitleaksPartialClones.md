# Gitleaks can pass after it scanned nothing

A Gitleaks scan was expected to fail when git cannot read a commit.
In a partial clone, git writes messages while it downloads missing file versions.
Gitleaks 8.30.1 then logs `ERR "stderr is not empty"`, stops, and reports zero commits and no leaks with exit code 0.

Fetch the file versions before the scan and set `GIT_NO_LAZY_FETCH=1`.
Fail when the log contains an `ERR` or `FTL` line.
See [the scan script](../../../../.github/scripts/History/ScanCommits.sh).
