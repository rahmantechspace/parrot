"""The rules for shortcuts a user may pick."""
import sys

import pytest

from parrot.backend.platform.hotkeys import HotkeyError, check_user_shortcut


def test_ctrl_space_is_allowed_on_a_mac_unless_macos_uses_it_for_keyboard_languages():
    free = lambda mods, key: None
    taken = lambda mods, key: "Select the previous input source"
    check_user_shortcut("ctrl+space", "darwin", mac_taken=free)               # switched off in macOS: fine
    with pytest.raises(HotkeyError) as e:
        check_user_shortcut("ctrl+space", "darwin", mac_taken=taken)
    assert "Input Sources" in str(e.value) and "Select the previous input source" in str(e.value)


def test_only_the_two_language_shortcuts_are_looked_up(monkeypatch):
    from parrot.backend.platform import hotkeys
    assert hotkeys.mac_input_source_shortcut({"alt"}, "space") is None
    assert hotkeys.mac_input_source_shortcut({"ctrl"}, "k") is None


def test_shortcuts_the_system_keeps_are_refused():
    for combo, platform in (("alt+space", "win32"), ("win+space", "win32"), ("cmd+space", "darwin"),
                            ("win+space", "darwin")):
        with pytest.raises(HotkeyError):
            check_user_shortcut(combo, platform, mac_taken=lambda mods, key: None)
    check_user_shortcut("ctrl+space", "win32")
    check_user_shortcut("alt+space", "darwin", mac_taken=lambda mods, key: None)


@pytest.mark.skipif(sys.platform != "darwin", reason="a Mac's settings: Windows refuses the Alt shortcuts in them")
def test_old_mac_default_shortcuts_move_and_chosen_ones_stay(tmp_path, monkeypatch):
    """Option+Space opens ChatGPT's quick window, so it is no longer Parrot's default on the Mac."""
    from parrot import config
    from parrot.backend.storage.json_store import Store
    monkeypatch.setattr(config, "IS_MAC", True)
    old = Store(tmp_path / "a.json", {})
    old.data.update({"settings_version": 9, "hotkey": "alt+space", "command_hotkey": "alt+shift+space"})
    config.migrate(old)
    assert (old.data["hotkey"], old.data["command_hotkey"]) == ("ctrl+shift+space", "ctrl+alt+shift+space")
    chosen = Store(tmp_path / "b.json", {})
    chosen.data.update({"settings_version": 9, "hotkey": "f5", "command_hotkey": "alt+shift+space"})
    config.migrate(chosen)
    assert (chosen.data["hotkey"], chosen.data["command_hotkey"]) == ("f5", "alt+shift+space")
