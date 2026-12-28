from __future__ import annotations

from tools.CheckCache.CheckSpec import CheckSpec

# research and vendor trees stay out because no source check inspects them
KForeign = ("examples", "modules", "re")

# tool settings belong to every key because they can change any finding
KSettings = (
    ".flake8",
    ".gitignore",
    "pyproject.toml",
    "setup.cfg",
    "tools/CheckCache/",
    "tox.ini",
    "uv.lock",
)

# source and interface suffixes are shared because formatters and type checkers read both
KPython = (".py", ".pyi")

# production roots are shared because both security scanners cover the same trees
KShipped = ("src/", "Cli/", "tools/", ".github/scripts/")

# the bandit exceptions match continuous integration so both runs report the same findings
KBanditSkips = "B101,B105,B314,B404,B405,B603,B607"

# the step runner keeps one definition of a check that lives inside a workflow
KStep = ("python", "-m", "tools.CheckCache.RunStep")

# repository rules read the whole tree because a new name anywhere can break them
KRepoChecks = (
    CheckSpec("Skills", ("bash", ".github/scripts/VerifySkills.sh")),
    CheckSpec("Binaries", ("bash", ".github/scripts/CheckBinaries.sh", ".")),
    CheckSpec("BinaryGuard", ("bash", "tests/Policy/BinaryGuard.sh")),
    CheckSpec("Paths", ("python", "-m", "tools.Policy.CheckPaths")),
    CheckSpec("Standards", (*KStep, "SteeringSync")),
    CheckSpec(
        "Imports",
        (*KStep, "ExplicitImports"),
        Suffixes=(".py",),
        Guards=(*KSettings, ".github/workflows/ExplicitImports.yml"),
    ),
    CheckSpec(
        "Ruff",
        ("python", "-m", "ruff", "check", "--no-cache", "."),
        Suffixes=(*KPython, ".ipynb", ".toml", ".gitignore"),
        Guards=KSettings,
    ),
)

# workflow rules read one folder so source edits never repeat them
KWorkflowChecks = (
    CheckSpec(
        "Pins",
        (*KStep, "WorkflowPins"),
        Roots=(".github/workflows/",),
        Guards=KSettings,
    ),
    CheckSpec(
        "Zizmor",
        ("zizmor", "--offline", "--pedantic", ".github/workflows"),
        Roots=(".github/",),
        Guards=KSettings,
    ),
)

# file rules judge one source at a time so an edit repeats only the edited files
KRuleChecks = (
    CheckSpec(
        "Replays",
        ("python", "-m", "tools.Donors.CheckReplays"),
        "File",
        ("src/",),
        (".py",),
        (*KSettings, "tools/Donors/"),
    ),
    CheckSpec(
        "Rationale",
        ("python", "-m", "tools.Steering.CheckRationaleComments"),
        "File",
        Suffixes=(".py",),
        Guards=(*KSettings, "tools/Policy/", "tools/Steering/"),
        Skips=KForeign,
    ),
)

# steering needs a separate vendor entry because that folder is verified as one unit
KSteeringChecks = (
    CheckSpec(
        "Steering",
        (
            "python",
            "-m",
            "tools.Steering.SteeringCompliance",
            "--baseline-file",
            "tools/Steering/SteeringBaseline.txt",
        ),
        "File",
        Suffixes=(".py",),
        Guards=(*KSettings, "tools/Steering/"),
        Skips=KForeign,
    ),
    CheckSpec(
        "Vendor",
        ("python", "-m", "tools.Steering.SteeringCompliance", "modules/PolicySentry"),
        Roots=("modules/PolicySentry/",),
        Guards=(*KSettings, "tools/Policy/", "tools/Steering/"),
    ),
)

# formatting and security scanners judge one source at a time so edits stay cheap
KScanChecks = (
    CheckSpec(
        "Black",
        ("python", "-m", "black", "--check", "--quiet", "--workers", "1"),
        "File",
        Suffixes=(*KPython, ".ipynb"),
        Guards=KSettings,
        Skips=KForeign,
    ),
    CheckSpec(
        "Bandit",
        ("python", "-m", "bandit", "-q", "-s", KBanditSkips),
        "File",
        KShipped,
        (".py",),
        (*KSettings, ".bandit"),
        (*KForeign, "tests"),
    ),
)

# slower analyses come last so cheap findings appear first
KDeepChecks = (
    CheckSpec(
        "Dlint",
        ("python", "-m", "flake8", "-j", "1", "--select=DUO"),
        "File",
        KShipped,
        (".py",),
        KSettings,
        (*KForeign, "tests"),
        64,
    ),
    CheckSpec(
        "Mypy",
        ("python", "-m", "mypy"),
        Suffixes=(*KPython, "py.typed"),
        Guards=(*KSettings, "mypy.ini"),
        Skips=("examples", "re"),
    ),
    CheckSpec(
        "Pyright",
        ("python", "-m", "pyright"),
        "Imports",
        ("src/", "Cli/", "tests/", "tools/"),
        KPython,
        (*KSettings, "pyrightconfig.json"),
        (*KForeign, "Oracle"),
    ),
)

# one list keeps the default run complete when a group gains an entry
KChecks = (
    *KRepoChecks,
    *KWorkflowChecks,
    *KRuleChecks,
    *KSteeringChecks,
    *KScanChecks,
    *KDeepChecks,
)
