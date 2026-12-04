"""Build dev/Parrot Dev.app: a tiny native launcher that runs Parrot from this source tree (macOS).

macOS grants Microphone and Accessibility per app. Running `python -m parrot` from a terminal makes the
terminal (or whatever launched it) the app that needs the permission. This launcher is a real app with a
stable identity: grant it Microphone and Accessibility once and it keeps them, because the launcher itself
never changes; it just starts the current code (.venv python, src/) and stays alive as its parent.

    python scripts/make_dev_app.py          # builds dev/Parrot Dev.app
    open "dev/Parrot Dev.app"
"""
from __future__ import annotations

import plistlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "dev" / "Parrot Dev.app"

LAUNCHER_C = r"""
#include <signal.h>
#include <spawn.h>
#include <stdlib.h>
#include <sys/wait.h>
#include <unistd.h>

extern char **environ;
static pid_t child = 0;

static void forward(int sig) { if (child > 0) kill(child, sig); }

int main(void) {
    setenv("PYTHONPATH", SRC_DIR, 1);
    setenv("PYTHONUNBUFFERED", "1", 1);
    if (chdir(ROOT_DIR) != 0) return 1;
    signal(SIGTERM, forward);
    signal(SIGINT, forward);
    signal(SIGHUP, forward);
    char *args[] = {PYTHON, "-m", "parrot", NULL};
    if (posix_spawn(&child, PYTHON, NULL, NULL, args, environ) != 0) return 1;
    int status = 0;
    while (waitpid(child, &status, 0) < 0) {}
    return WIFEXITED(status) ? WEXITSTATUS(status) : 1;
}
"""


def main():
    if sys.platform != "darwin":
        sys.exit("Parrot Dev.app is for macOS")
    python = ROOT / ".venv" / "bin" / "python"
    if not python.exists():
        sys.exit("create the .venv first")
    if APP.exists():
        shutil.rmtree(APP)
    macos = APP / "Contents" / "MacOS"
    res = APP / "Contents" / "Resources"
    macos.mkdir(parents=True)
    res.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        c = Path(tmp) / "launcher.c"
        c.write_text(LAUNCHER_C)
        subprocess.run(["clang", "-O2", "-o", str(macos / "parrot-dev"), str(c),
                        f'-DPYTHON="{python}"', f'-DSRC_DIR="{ROOT / "src"}"', f'-DROOT_DIR="{ROOT}"'],
                       check=True)
    icon = ROOT / "packaging" / "Parrot.icns"
    if icon.exists():
        shutil.copy(icon, res / "Parrot.icns")
    plist = {
        "CFBundleName": "Parrot Dev",
        "CFBundleDisplayName": "Parrot Dev",
        "CFBundleIdentifier": "app.heyparrot.desktop.dev",
        "CFBundleExecutable": "parrot-dev",
        "CFBundleIconFile": "Parrot.icns",
        "CFBundlePackageType": "APPL",
        "CFBundleShortVersionString": "2.0-dev",
        "CFBundleVersion": "1",
        "LSUIElement": True,
        "LSMinimumSystemVersion": "12.0",
        "NSHighResolutionCapable": True,
        "NSMicrophoneUsageDescription": "Parrot listens while you dictate so it can type what you say.",
        "NSAppleEventsUsageDescription": "Parrot works with Excel and other apps when you ask it to.",
    }
    with open(APP / "Contents" / "Info.plist", "wb") as f:
        plistlib.dump(plist, f)
    subprocess.run(["codesign", "--force", "--sign", "-", str(APP)], check=True)
    print("built", APP)


if __name__ == "__main__":
    main()
