"""Where Civ 6, its SDK and Claude Desktop keep their files, per platform.

macOS paths were checked on a real install. Windows and Linux paths follow
civ6-mcp's tested setup (the Mods folder sits next to Saves; on Windows the
tuner needs the Civ VI SDK from Steam's Tools) and haven't been verified on a
real machine yet, so every Civ path can be overridden with an environment
variable and `doctor` lists everything it tried.

Windows details handled here: Documents can be redirected (OneDrive, another
drive), so the real folder comes from the registry; Steam libraries can live
on any drive, so they come from libraryfolders.vdf; and Claude Desktop
installed as a packaged app keeps its config under LocalAppData\\Packages.
"""

from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

CIV = "Sid Meier's Civilization VI"
SDK = "Sid Meier's Civilization VI SDK"


@dataclass(frozen=True)
class CivPaths:
    platform: str  # mac | windows | linux
    app_options: list[Path]  # candidates, most likely first
    mods_dir: list[Path]
    claude_desktop_config: Path
    sdk: list[Path] = field(default_factory=list)  # Windows: where the Civ VI SDK may be installed


def platform_key() -> str:
    if sys.platform == "darwin":
        return "mac"
    if sys.platform.startswith("win"):
        return "windows"
    return "linux"


def is_wsl() -> bool:
    """Running inside WSL, where the connection to the game on Windows is unreliable."""
    if platform_key() != "linux":
        return False
    try:
        return "microsoft" in Path("/proc/version").read_text().lower()
    except OSError:
        return False


def _dedupe(paths: list[Path]) -> list[Path]:
    seen, out = set(), []
    for p in paths:
        key = str(p).lower()
        if key not in seen:
            seen.add(key)
            out.append(p)
    return out


def _registry(key: str, value: str) -> str | None:
    try:
        import winreg  # Windows only
    except ImportError:
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
            v, _ = winreg.QueryValueEx(k, value)
            return os.path.expandvars(str(v))
    except OSError:
        return None


def windows_documents(home: Path) -> list[Path]:
    """The Documents folder: the registry's shell folder first (it follows
    OneDrive or a moved Documents), then the usual places."""
    docs = _registry(r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders", "Personal")
    out = [Path(docs)] if docs else []
    return _dedupe(out + [home / "OneDrive" / "Documents", home / "Documents"])


def steam_libraries() -> list[Path]:
    """Steam library folders on Windows: the Steam install and every library
    listed in its libraryfolders.vdf (games can be on any drive)."""
    roots = []
    reg = _registry(r"Software\Valve\Steam", "SteamPath")
    if reg:
        roots.append(Path(reg))
    for env in ("ProgramFiles(x86)", "ProgramFiles"):
        if os.environ.get(env):
            roots.append(Path(os.environ[env]) / "Steam")
    libs = list(roots)
    for root in roots:
        vdf = root / "steamapps" / "libraryfolders.vdf"
        try:
            text = vdf.read_text(errors="replace")
        except OSError:
            continue
        for m in re.finditer(r'"path"\s+"([^"]+)"', text):
            libs.append(Path(m.group(1).replace("\\\\", "\\")))
    return _dedupe(libs)


def _claude_config_windows(roaming: Path, local: Path) -> Path:
    """%APPDATA%\\Claude, unless Claude Desktop is a packaged app, which
    redirects that folder under LocalAppData\\Packages."""
    try:
        for pkg in sorted((local / "Packages").glob("Claude_*")):
            d = pkg / "LocalCache" / "Roaming" / "Claude"
            if d.is_dir():
                return d / "claude_desktop_config.json"
    except OSError:
        pass
    return roaming / "Claude" / "claude_desktop_config.json"


def civ_paths() -> CivPaths:
    home = Path.home()
    plat = platform_key()
    sdk: list[Path] = []
    if plat == "mac":
        base = home / "Library" / "Application Support" / CIV
        app = [base / "Firaxis Games" / CIV / "AppOptions.txt"]
        mods = [base / CIV / "Mods"]
        claude = home / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
    elif plat == "windows":
        local = Path(os.environ.get("LOCALAPPDATA", home / "AppData" / "Local"))
        roaming = Path(os.environ.get("APPDATA", home / "AppData" / "Roaming"))
        my_games = [d / "My Games" / CIV for d in windows_documents(home)]
        app = [local / "Firaxis Games" / CIV / "AppOptions.txt"] + [g / "AppOptions.txt" for g in my_games]
        mods = [g / "Mods" for g in my_games]
        claude = _claude_config_windows(roaming, local)
        sdk = [lib / "steamapps" / "common" / SDK for lib in steam_libraries()]
    else:
        base = home / ".local" / "share" / "aspyr-media" / CIV
        app = [base / "AppOptions.txt"]
        mods = [base / "Mods"]
        claude = home / ".config" / "Claude" / "claude_desktop_config.json"

    if os.environ.get("VIZIER_APPOPTIONS"):
        app = [Path(os.environ["VIZIER_APPOPTIONS"])]
    if os.environ.get("VIZIER_MODS_DIR"):
        mods = [Path(os.environ["VIZIER_MODS_DIR"])]
    if os.environ.get("VIZIER_SDK_DIR"):
        sdk = [Path(os.environ["VIZIER_SDK_DIR"])]
    return CivPaths(plat, app, mods, claude, sdk)


def first_existing(paths: list[Path]) -> Path | None:
    return next((p for p in paths if p.exists()), None)


def bundled_mod_dir() -> Path | None:
    """The VizierAlerts mod: packaged inside the wheel, or in the repo checkout."""
    here = Path(__file__).resolve().parent
    for candidate in (here / "mod" / "VizierAlerts", here.parents[1] / "mod" / "VizierAlerts"):
        if (candidate / "VizierAlerts.modinfo").exists():
            return candidate
    return None
