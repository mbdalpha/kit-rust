from __future__ import annotations

import platform as Platform
from collections import Counter
from collections.abc import Sequence
from datetime import UTC
from datetime import datetime as DateTime
from datetime import timedelta as TimeDelta
from pathlib import Path as FilePath

from tools.TestShards.Reuse.Cache.ComputeGuard import ComputeGuard
from tools.TestShards.Reuse.Cache.ReadTree import ReadTree
from tools.TestShards.Reuse.Select.LoadCache import LoadCache
from tools.TestShards.Reuse.Select.ReuseChoice import ReuseChoice
from tools.TestShards.Reuse.Select.SelectReuse import SelectReuse

# guard reason must remain consistent across callers so dependency changes cannot revive stale passing results
KGuardReason = (
    "the Python version, dependencies, pytest configuration, or test tooling changed"
)


# the shard matrix needs one real run so a complete match still proves the test environment works
def KeepCanary(Choice: ReuseChoice) -> ReuseChoice:
    Sizes = Counter(TestId.split("::", 1)[0] for TestId in Choice.Outcomes)
    _, Canary = min((Count, ModKey) for ModKey, Count in Sizes.items())
    Outcomes = {
        TestId: Outcome
        for TestId, Outcome in Choice.Outcomes.items()
        if TestId.split("::", 1)[0] != Canary
    }
    Entries = {
        ModKey: Entry for ModKey, Entry in Choice.Entries.items() if ModKey != Canary
    }
    return ReuseChoice(
        Choice.Run,
        Outcomes,
        Entries,
        "the only collected module checks the environment",
    )


# choose reuse must resolve unambiguously so dependency changes cannot revive stale passing results
def ChooseReuse(
    CachePath: FilePath | None,
    TreePath: FilePath | None,
    MaxAge: float,
    TestIds: Sequence[str],
) -> ReuseChoice:
    if CachePath is None or TreePath is None or not CachePath.is_file():
        return ReuseChoice("", {}, {}, "no earlier merge-group test cache is available")
    try:
        Cache = LoadCache(CachePath)
        TreeInfo = ReadTree(TreePath.read_bytes())
        if Cache.Guard != ComputeGuard(TreeInfo.Blobs, Platform.python_version()):
            return ReuseChoice(Cache.Run, {}, {}, KGuardReason)
        Oldest = DateTime.now(UTC) - TimeDelta(days=MaxAge)
        Choice = SelectReuse(TestIds, Cache, TreeInfo, Oldest)
        if len(Choice.Outcomes) == len(TestIds):
            return KeepCanary(Choice)
        return Choice
    except (OSError, TypeError, UnicodeError, ValueError) as ErrorInfo:
        return ReuseChoice("", {}, {}, f"the test cache cannot be read: {ErrorInfo}")
