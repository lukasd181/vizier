"""`vizier setup` and `vizier doctor` against temporary files, never the real ones."""

import json
from pathlib import Path

import pytest

from vizier import admin
from vizier.paths import CivPaths, bundled_mod_dir, civ_paths


@pytest.fixture
def fake_paths(tmp_path, monkeypatch):
    app = tmp_path / "AppOptions.txt"
    app.write_text("[Video]\nFullScreen 0\n\n[Debug]\n;Enable FireTuner.\nEnableTuner 0\n")
    paths = CivPaths("mac", [app], [tmp_path / "Mods"], tmp_path / "Claude" / "claude_desktop_config.json")
    monkeypatch.setattr(admin, "civ_paths", lambda: paths)
    monkeypatch.setenv("VIZIER_DB", str(tmp_path / "db.sqlite3"))
    return paths


def test_setup_turns_tuner_on_installs_mod_and_registers(fake_paths):
    assert admin.setup(yes=True, claude_desktop=True) == 0
    app = fake_paths.app_options[0]
    assert admin.tuner_setting(app) == 1
    assert "FullScreen 0" in app.read_text()  # nothing else touched
    assert app.with_name("AppOptions.txt.vizier-backup").read_text().count("EnableTuner 0") == 1
    assert (fake_paths.mods_dir[0] / "VizierAlerts" / "VizierAlerts.modinfo").exists()
    cfg = json.loads(fake_paths.claude_desktop_config.read_text())
    assert cfg["mcpServers"]["vizier"]["args"] == ["-m", "vizier"]


def test_setup_keeps_other_claude_servers(fake_paths):
    cfg = fake_paths.claude_desktop_config
    cfg.parent.mkdir(parents=True)
    cfg.write_text(json.dumps({"preferences": {"x": 1}, "mcpServers": {"other": {"command": "x"}}}))
    admin.setup(yes=True, claude_desktop=True)
    data = json.loads(cfg.read_text())
    assert data["preferences"] == {"x": 1} and set(data["mcpServers"]) == {"other", "vizier"}
    assert cfg.with_name(cfg.name + ".vizier-backup").exists()


def test_setup_without_consent_changes_nothing(fake_paths, monkeypatch):
    monkeypatch.setattr("builtins.input", lambda *_: "n")
    before = fake_paths.app_options[0].read_text()
    admin.setup(yes=False, claude_desktop=True)
    assert fake_paths.app_options[0].read_text() == before
    assert not fake_paths.mods_dir[0].exists() and not fake_paths.claude_desktop_config.exists()


def test_doctor_reports_without_changing_anything(fake_paths, capsys):
    before = fake_paths.app_options[0].read_text()
    code = admin.doctor(port=1)  # nothing listens on port 1
    out = capsys.readouterr().out
    assert code == 1
    assert "EnableTuner 0" in out and "Cannot connect" in out
    assert fake_paths.app_options[0].read_text() == before


def test_mod_is_bundled():
    assert bundled_mod_dir() is not None


@pytest.mark.parametrize("plat", ["darwin", "win32", "linux"])
def test_platform_paths(plat, monkeypatch, tmp_path):
    monkeypatch.setattr("sys.platform", plat)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.delenv("VIZIER_APPOPTIONS", raising=False)
    monkeypatch.delenv("VIZIER_MODS_DIR", raising=False)
    p = civ_paths()
    assert p.app_options[0].name == "AppOptions.txt"
    assert p.mods_dir[0].name == "Mods" and "Civilization VI" in str(p.mods_dir[0])
    assert p.claude_desktop_config.name == "claude_desktop_config.json"


# --- Windows -------------------------------------------------------------------


def test_windows_documents_follow_onedrive(monkeypatch, tmp_path):
    from vizier import paths

    moved = tmp_path / "OneDrive - Contoso" / "Documents"
    monkeypatch.setattr(paths, "_registry", lambda key, value: str(moved) if value == "Personal" else None)
    docs = paths.windows_documents(tmp_path)
    assert docs[0] == moved  # the registry's real Documents folder comes first
    assert tmp_path / "Documents" in docs


def test_steam_libraries_read_libraryfolders(monkeypatch, tmp_path):
    from vizier import paths

    steam = tmp_path / "Steam"
    (steam / "steamapps").mkdir(parents=True)
    (steam / "steamapps" / "libraryfolders.vdf").write_text(
        '"libraryfolders"\n{\n "0" { "path" "C:\\\\Program Files (x86)\\\\Steam" }\n'
        ' "1" { "path" "D:\\\\SteamLibrary" }\n}\n'
    )
    monkeypatch.setattr(paths, "_registry", lambda key, value: str(steam) if value == "SteamPath" else None)
    monkeypatch.delenv("ProgramFiles(x86)", raising=False)
    monkeypatch.delenv("ProgramFiles", raising=False)
    libs = [str(p) for p in paths.steam_libraries()]
    assert libs[0] == str(steam) and "D:\\SteamLibrary" in libs


def test_claude_config_for_packaged_app(tmp_path):
    from vizier.paths import _claude_config_windows

    roaming, local = tmp_path / "Roaming", tmp_path / "Local"
    assert _claude_config_windows(roaming, local) == roaming / "Claude" / "claude_desktop_config.json"
    packaged = local / "Packages" / "Claude_pzs8sxrjxfjjc" / "LocalCache" / "Roaming" / "Claude"
    packaged.mkdir(parents=True)
    assert _claude_config_windows(roaming, local) == packaged / "claude_desktop_config.json"


@pytest.fixture
def windows_paths(tmp_path, monkeypatch):
    paths = CivPaths("windows", [tmp_path / "missing" / "AppOptions.txt"], [tmp_path / "My Games" / "Mods"],
                     tmp_path / "Claude" / "claude_desktop_config.json", [tmp_path / "no-sdk"])
    (tmp_path / "My Games").mkdir()
    monkeypatch.setattr(admin, "civ_paths", lambda: paths)
    monkeypatch.setattr(admin, "firetuner_running", lambda: True)
    monkeypatch.setenv("VIZIER_DB", str(tmp_path / "db.sqlite3"))
    return paths


def test_windows_setup_guides_through_sdk_and_game_option(windows_paths, capsys):
    assert admin.setup(yes=True, claude_desktop=False) == 0
    out = capsys.readouterr().out
    assert "Civ VI SDK not found" in out and "Steam" in out and "Tools" in out
    assert "FireTuner is open" in out
    assert "Options → Game → 'Tuner (disables achievements)'" in out  # no AppOptions.txt needed on Windows
    assert (windows_paths.mods_dir[0] / "VizierAlerts" / "VizierAlerts.modinfo").exists()


def test_windows_doctor_flags_missing_sdk_and_firetuner(windows_paths, capsys):
    assert admin.doctor(port=1) == 1
    out = capsys.readouterr().out
    assert "Civ VI SDK" in out and "FireTuner app" in out
    assert "AppOptions.txt not found; make sure Options" in out  # a warning, not a failure, on Windows


def test_setup_refuses_wsl(fake_paths, monkeypatch, capsys):
    monkeypatch.setattr(admin, "is_wsl", lambda: True)
    assert admin.setup(yes=True) == 1
    assert "WSL" in capsys.readouterr().out
    assert admin.tuner_setting(fake_paths.app_options[0]) == 0  # nothing changed
