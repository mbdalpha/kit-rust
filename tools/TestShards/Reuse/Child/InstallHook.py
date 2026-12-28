from __future__ import annotations

import sysconfig as SysConfig
from pathlib import Path as FilePath

# the start file stays inert unless a tracked session exports the recording folder
KHookLine = (
    "import os, runpy; os.environ.get('KIT_TRACK_DIR') and "
    "runpy.run_path(os.environ['KIT_TRACK_HOOK'], run_name='__main__')\n"
)


# the installed environment needs one start file so every python child can report what it read
def MainRun() -> int:
    HookPath = FilePath(SysConfig.get_paths()["purelib"]) / "KitTrack.pth"
    _ = HookPath.write_text(KHookLine, encoding="utf-8")
    print(f"python children report their reads through {HookPath}")
    return 0


if __name__ == "__main__":
    raise SystemExit(MainRun())
