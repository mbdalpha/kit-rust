from __future__ import annotations

import os as OsLib


# a process that still runs can read more files after its record was collected
def IsRunning(ProcessId: int) -> bool:
    try:
        OsLib.kill(ProcessId, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True
