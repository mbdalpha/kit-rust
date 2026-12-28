from __future__ import annotations

import os as OsLib
import sys as System
from collections.abc import Callable
from json import dumps as DumpJson
from types import FrameType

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


# one log per process keeps each line durable even when the process is killed
class ChildLogFile:

    # the header names the parent so the session can prove that no started process stayed silent
    def __init__(self, OutDir: str, RootText: str, CopyText: str) -> None:
        super().__init__()
        self.OutDir = OutDir
        self.Roots = [
            FolderText + OsLib.sep for FolderText in (CopyText, RootText) if FolderText
        ]
        self.Seen: set[str] = set()
        self.Folders: dict[str, str] = {}
        self.Handle = -1
        self.StartLog()

    # a forked copy needs its own log because it has its own parent and its own children
    def StartLog(self) -> None:
        self.Seen = set()
        NameText = f"Child-{OsLib.getpid()}-{OsLib.urandom(6).hex()}.log"
        Flags = OsLib.O_WRONLY | OsLib.O_CREAT | OsLib.O_EXCL | OsLib.O_APPEND
        self.Handle = OsLib.open(OsLib.path.join(self.OutDir, NameText), Flags, 0o600)
        Header = {
            "Pid": OsLib.getpid(),
            "Parent": OsLib.getppid(),
            "Module": OsLib.environ.get("KIT_TRACK_MODULE", ""),
            "Python": System.version.split()[0],
            "Helper": any(
                "multiprocessing" in WordText for WordText in System.orig_argv
            ),
        }
        self.WriteLine("H", DumpJson(Header))

    # single append writes stay whole when several threads record at once
    def WriteLine(self, KindText: str, Text: str) -> None:
        if KindText in "FD":
            if KindText + Text in self.Seen:
                return
            self.Seen.add(KindText + Text)
        _ = OsLib.write(self.Handle, (DumpJson([KindText, Text]) + "\n").encode())


# path objects convert themselves because audit events keep the value that the caller passed
def ReadPath(PathValue: object) -> str | None:
    Convert: object = getattr(PathValue, "__fspath__", None)
    PlainValue = Convert() if callable(Convert) else PathValue
    return OsLib.fsdecode(PlainValue) if isinstance(PlainValue, (str, bytes)) else None


# compiled reads name their source because only the source belongs to the revision
def NameSource(RelText: str) -> str:
    Folder, _, NameText = RelText.rpartition("/")
    if NameText == KCacheFolder:
        return Folder
    if Folder.rpartition("/")[2] != KCacheFolder:
        return RelText
    return f"{Folder[: -len(KCacheFolder)]}{NameText.split('.')[0]}.py"


# only repository files belong to the revision so every other path is dropped here
def TrimRoot(RealText: str, Roots: list[str]) -> str | None:
    for RootText in Roots:
        if RealText + OsLib.sep == RootText:
            return ""
        if RealText.startswith(RootText):
            Parts = RealText[len(RootText) :].split(OsLib.sep)
            return None if KSkippedParts.intersection(Parts) else "/".join(Parts)
    return None


# path handling stays apart from the log because the session checks paths in its own way
class PathRecorder(ChildLogFile):

    # paths outside the checkout are not part of the candidate revision
    def Locate(self, FullText: str) -> str | None:
        Folder, NameText = OsLib.path.split(FullText)
        if Folder not in self.Folders:
            self.Folders[Folder] = OsLib.path.realpath(Folder)
        RealText = OsLib.path.join(self.Folders[Folder], NameText)
        if OsLib.path.islink(RealText):
            RealText = OsLib.path.realpath(RealText)
        return TrimRoot(RealText, self.Roots)

    # directory handles resolve through the kernel because the audit event only carries the relative name
    def NotePath(self, PathValue: object, KindText: str) -> None:
        if isinstance(PathValue, int):
            if KindText == "F":
                return
            PathValue = OsLib.readlink(f"/proc/self/fd/{PathValue}")
        PathText = ReadPath(PathValue)
        if PathText is None:
            return
        RelText = self.Locate(OsLib.path.abspath(PathText))
        if RelText is None or (KindText == "F" and not RelText):
            return
        if KindText == "F" and OsLib.path.isdir(PathText):
            KindText = "D"
        SourceText = NameSource(RelText)
        if KindText == "F" or SourceText == RelText:
            self.WriteLine(KindText, SourceText)


# event handling is separate because only started programs judge their own children
class ChildRecorder(PathRecorder):

    # every other start must make the module opaque because its reads stay unknown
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


# write only opens cannot carry information into the process
def IsReading(ModeValue: object, FlagValue: object) -> bool:
    if isinstance(ModeValue, str):
        return "r" in ModeValue or "+" in ModeValue
    if isinstance(FlagValue, int):
        ModeMask = OsLib.O_RDONLY | OsLib.O_WRONLY | OsLib.O_RDWR
        return FlagValue & ModeMask != OsLib.O_WRONLY
    return True


# the standard library announces one start twice when it uses the faster system call
def IsNested(EventName: str) -> bool:
    if EventName != "os.posix_spawn":
        return False
    GetFrame: object = getattr(System, "_getframe", None)
    Walker = GetFrame() if callable(GetFrame) else None
    for _ in range(7):
        if not isinstance(Walker, FrameType):
            return False
        if Walker.f_globals.get("__name__") == "subprocess":
            return True
        Walker = Walker.f_back
    return False


# commands may arrive as one text or as a list so only lists are taken apart
def IsWordList(Words: object) -> bool:
    return isinstance(Words, (list, tuple))


# a missing executable means the first command word names the program
def FindProgram(Program: object, Words: object) -> object:
    if Program is not None:
        return Program
    TakeWord: object = getattr(Words, "__getitem__", None)
    return TakeWord(0) if IsWordList(Words) and callable(TakeWord) else Words


# only programs beside this interpreter load the start hook and can therefore check in
def IsTracked(EventName: str, ArgList: tuple[object, ...]) -> bool:
    if EventName == "os.fork":
        return True
    if EventName != "subprocess.Popen":
        return False
    PathText = ReadPath(FindProgram(ArgList[0], ArgList[1]))
    Folder = OsLib.path.dirname(System.executable)
    return bool(Folder and PathText) and OsLib.path.dirname(PathText or "") == Folder


# relative opens need the directory behind their handle because the audit event omits it
def WrapOpen(
    OpenRaw: object,
    NotePath: Callable[[object, str], None],
    WriteLine: Callable[[str, str], None],
) -> object:
    if not callable(OpenRaw):
        raise TypeError("the system open call is not callable")

    # the original call keeps every argument so tracked programs behave exactly as before
    def OpenTracked(*ArgList: object, **NamedArgs: object) -> object:
        Handle = NamedArgs.get("dir_fd")
        if Handle is None:
            return OpenRaw(*ArgList, **NamedArgs)
        try:
            BaseText = OsLib.readlink(f"/proc/self/fd/{Handle}")
            PathValue = NamedArgs["path"] if "path" in NamedArgs else ArgList[0]
            FlagValue = NamedArgs["flags"] if "flags" in NamedArgs else ArgList[1]
            if IsReading(None, FlagValue) and isinstance(PathValue, (str, bytes)):
                PathText = OsLib.path.join(BaseText, OsLib.fsdecode(PathValue))
                NotePath(PathText, "F")
            elif not isinstance(PathValue, (str, bytes)):
                WriteLine("X", "opened an unusual path behind a handle")
        except (OSError, IndexError, TypeError, ValueError):
            WriteLine("X", "opened a path behind an unknown directory handle")
        KQuiet.add(GetThread())
        try:
            return OpenRaw(*ArgList, **NamedArgs)
        finally:
            KQuiet.discard(GetThread())

    return OpenTracked


# thread identity keeps one handled open from hiding a read in a different thread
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

    OpenCall = WrapOpen(OsLib.open, Recorder.NotePath, Recorder.WriteLine)
    setattr(OsLib, "open", OpenCall)
    OsLib.register_at_fork(after_in_child=Recorder.StartLog)
    System.addaudithook(HandleAudit)


if __name__ == "__main__":
    StartChild()
