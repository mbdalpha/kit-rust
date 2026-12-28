from __future__ import annotations

import os as OsLib
import sys as System
from collections.abc import Callable
from json import dumps as DumpJson

# interpreter caches name their source so a compiled read still records the file that decides its content
KCacheFolder = "__pycache__"

# these folders hold installed or derived files that the lock file already covers
KSkippedParts = frozenset(
    {".git", ".pytest_cache", ".venv", "node_modules", "site-packages"}
)

# every event that starts another program must be answered by that program checking in
KSpawnEvents = frozenset(
    {
        "os.fork",
        "os.forkpty",
        "os.posix_spawn",
        "os.spawn",
        "os.startfile",
        "os.system",
        "pty.spawn",
        "subprocess.Popen",
    }
)


# one recorder per process keeps each line durable even when the process is killed
class ChildRecorder:
    # the header names the parent so the session can prove that no started process stayed silent
    def __init__(self, OutDir: str, RootText: str, CopyText: str) -> None:
        self.OutDir = OutDir
        self.Roots = [Root + OsLib.sep for Root in (CopyText, RootText) if Root]
        self.Seen: set[str] = set()
        self.Handle = -1
        self.OpenRaw: Callable[..., int] = OsLib.open
        self.StartLog()

    # a forked copy needs its own log because it has its own parent and its own children
    def StartLog(self) -> None:
        self.Seen = set()
        NameText = f"Child-{OsLib.getpid()}-{OsLib.urandom(6).hex()}.log"
        Flags = OsLib.O_WRONLY | OsLib.O_CREAT | OsLib.O_EXCL | OsLib.O_APPEND
        self.Handle = self.OpenRaw(OsLib.path.join(self.OutDir, NameText), Flags, 0o600)
        Header = {
            "Pid": OsLib.getpid(),
            "Parent": OsLib.getppid(),
            "Module": OsLib.environ.get("KIT_TRACK_MODULE", ""),
            "Python": System.version.split()[0],
            "Helper": any("multiprocessing" in Word for Word in System.orig_argv),
        }
        self.WriteLine("H", DumpJson(Header))

    # single append writes stay whole when several threads record at once
    def WriteLine(self, Kind: str, Text: str) -> None:
        if Kind in "FD":
            if Kind + Text in self.Seen:
                return
            self.Seen.add(Kind + Text)
        _ = OsLib.write(self.Handle, (DumpJson([Kind, Text]) + "\n").encode())

    # paths outside the checkout are not part of the candidate revision
    def Locate(self, FullText: str) -> str | None:
        RealText = OsLib.path.realpath(FullText)
        for RootText in self.Roots:
            if RealText + OsLib.sep == RootText:
                return ""
            if RealText.startswith(RootText):
                Parts = RealText[len(RootText) :].split(OsLib.sep)
                return None if KSkippedParts.intersection(Parts) else "/".join(Parts)
        return None

    # reads and listings become dependencies while unexplained starts make the module opaque
    def Note(self, EventName: str, ArgList: tuple[object, ...]) -> None:
        if EventName == "open":
            if IsReading(ArgList[1], ArgList[2]):
                self.NotePath(ArgList[0], "F")
        elif EventName in {"os.listdir", "os.scandir"}:
            self.NotePath("." if ArgList[0] is None else ArgList[0], "D")
        elif EventName == "os.exec":
            self.WriteLine("X", "replaced its own program")
        elif EventName in KSpawnEvents and not IsNested(EventName):
            self.WriteLine("S" if IsTracked(EventName, ArgList) else "X", EventName)

    # directory handles resolve through the kernel because the audit event only carries the relative name
    def NotePath(self, PathValue: object, Kind: str) -> None:
        if isinstance(PathValue, int):
            if Kind == "F":
                return
            PathValue = OsLib.readlink(f"/proc/self/fd/{PathValue}")
        if not isinstance(PathValue, (str, bytes, OsLib.PathLike)):
            return
        PathText = OsLib.fsdecode(PathValue)
        RelText = self.Locate(OsLib.path.abspath(PathText))
        if RelText is None or (Kind == "F" and not RelText):
            return
        Folder, _, NameText = RelText.rpartition("/")
        if Kind == "F" and Folder.rpartition("/")[2] == KCacheFolder:
            RelText = f"{Folder[: -len(KCacheFolder)]}{NameText.split('.')[0]}.py"
        elif Kind == "D" and RelText.rpartition("/")[2] == KCacheFolder:
            return
        elif Kind == "F" and OsLib.path.isdir(PathText):
            Kind = "D"
        self.WriteLine(Kind, RelText)


# write only opens cannot carry information into the process
def IsReading(ModeValue: object, FlagValue: object) -> bool:
    if isinstance(ModeValue, str):
        return "r" in ModeValue or "+" in ModeValue
    if isinstance(FlagValue, int):
        Mask = OsLib.O_RDONLY | OsLib.O_WRONLY | OsLib.O_RDWR
        return FlagValue & Mask != OsLib.O_WRONLY
    return True


# the standard library announces one start twice when it uses the faster system call
def IsNested(EventName: str) -> bool:
    if EventName != "os.posix_spawn":
        return False
    FrameInfo = System._getframe()  # pyright: ignore[reportPrivateUsage]
    Walker = FrameInfo.f_back
    for _ in range(6):
        if Walker is None:
            return False
        if Walker.f_globals.get("__name__") == "subprocess":
            return True
        Walker = Walker.f_back
    return False


# only programs beside this interpreter load the start hook and can therefore check in
def IsTracked(EventName: str, ArgList: tuple[object, ...]) -> bool:
    if EventName == "os.fork":
        return True
    if EventName != "subprocess.Popen":
        return False
    Program = ArgList[0]
    if Program is None:
        Words = ArgList[1]
        Program = Words[0] if isinstance(Words, (list, tuple)) and Words else Words
    if not isinstance(Program, (str, bytes, OsLib.PathLike)):
        return False
    Folder = OsLib.path.dirname(System.executable)
    return bool(Folder) and OsLib.path.dirname(OsLib.fsdecode(Program)) == Folder


# relative opens need the directory behind their handle because the audit event omits it
def WrapOpen(Recorder: ChildRecorder) -> Callable[..., int]:
    # the original call keeps every argument so tracked programs behave exactly as before
    def OpenTracked(path: object, flags: int, *Rest: int, **Named: int | None) -> int:
        Handle = Named.get("dir_fd")
        if Handle is None:
            return Recorder.OpenRaw(path, flags, *Rest, **Named)
        try:
            Base = OsLib.readlink(f"/proc/self/fd/{Handle}")
            if IsReading(None, flags):
                Recorder.NotePath(OsLib.path.join(Base, OsLib.fsdecode(path)), "F")  # type: ignore[arg-type]
        except (OSError, TypeError, ValueError):
            Recorder.WriteLine("X", "opened a path behind an unknown directory handle")
        KQuiet.add(GetThread())
        try:
            return Recorder.OpenRaw(path, flags, *Rest, **Named)
        finally:
            KQuiet.discard(GetThread())

    return OpenTracked


# thread identity keeps one handled open from hiding a different thread's read
def GetThread() -> int:
    from _thread import get_ident as GetIdent

    return GetIdent()


# threads listed here already recorded the open that is about to raise an audit event
KQuiet: set[int] = set()


# the hook stays inert unless a tracked test session asked for it
def StartChild() -> None:
    OutDir = OsLib.environ.get("KIT_TRACK_DIR", "")
    RootText = OsLib.environ.get("KIT_TRACK_ROOT", "")
    if not OutDir or not RootText or not OsLib.path.isdir(OutDir):
        return
    if getattr(System, "KitTracked", False):
        return
    setattr(System, "KitTracked", True)
    Recorder = ChildRecorder(OutDir, RootText, OsLib.environ.get("KIT_TRACK_COPY", ""))

    # a failure inside the hook must cost reuse rather than hide a dependency
    def HandleAudit(EventName: str, ArgList: tuple[object, ...]) -> None:
        if EventName == "open" and GetThread() in KQuiet:
            return
        try:
            Recorder.Note(EventName, ArgList)
        except Exception as ErrorInfo:
            Recorder.WriteLine("X", f"failed to record {EventName}: {ErrorInfo}")

    setattr(OsLib, "open", WrapOpen(Recorder))
    OsLib.register_at_fork(after_in_child=Recorder.StartLog)
    System.addaudithook(HandleAudit)


if __name__ == "__main__":
    StartChild()
