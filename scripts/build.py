"""Build Parrot for this OS.

    python scripts/build.py            # tests -> PyInstaller -> dist/Parrot.app + Parrot-<ver>.dmg  (macOS)
                                       #                       dist/Parrot/ + Parrot-Setup-<ver>.exe (Windows)
    python scripts/build.py --skip-tests

Signing (optional, picked up from the environment):
    macOS    APPLE_SIGN_IDENTITY="Developer ID Application: …"  (+ APPLE_ID / APPLE_TEAM_ID /
             APPLE_APP_PASSWORD to notarize). Without it, a local "Parrot Developer" certificate is used when
             one exists (scripts/macos_signing_cert.sh makes it): same Gatekeeper step as ad-hoc, but macOS keeps
             the app's permissions across rebuilds. Ad-hoc only as the last resort.
    Windows  WINDOWS_CERT_PATH + WINDOWS_CERT_PASSWORD (signtool)
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
sys.path.insert(0, str(ROOT / "src"))
from parrot import __version__  # noqa: E402


def run(cmd, **kw):
    print("$", " ".join(str(c) for c in cmd), flush=True)
    subprocess.run([str(c) for c in cmd], check=True, cwd=ROOT, **kw)


def tests():
    run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"])


def pyinstaller():
    if sys.platform == "win32":
        # pre-generate the UI Automation wrappers so the exe never needs comtypes' code generator
        run([sys.executable, "-c", "import comtypes.client as c; c.GetModule('UIAutomationCore.dll')"])
    run([sys.executable, "-m", "PyInstaller", "packaging/parrot.spec", "--noconfirm", "--clean",
         "--distpath", DIST, "--workpath", ROOT / "build"])


def local_identity() -> str | None:
    """A "Parrot Developer" certificate made by scripts/macos_signing_cert.sh: one stable identity, so macOS keeps
    the app's permissions across rebuilds (an ad-hoc signature changes with every build)."""
    try:
        out = subprocess.run(["security", "find-identity", "-v", "-p", "codesigning"], capture_output=True, text=True,
                             timeout=10).stdout
    except Exception:  # noqa: BLE001
        return None
    return "Parrot Developer" if '"Parrot Developer"' in out else None


def macos_package():
    app = DIST / "Parrot.app"
    ident = os.environ.get("APPLE_SIGN_IDENTITY")
    if ident:
        run(["codesign", "--deep", "--force", "--options", "runtime", "--timestamp",
             "--entitlements", "packaging/macos/entitlements.plist", "--sign", ident, app])
    else:
        run(["codesign", "--deep", "--force", "--sign", "-", app])          # ad-hoc: runs locally
    dmg = DIST / f"Parrot-{__version__}.dmg"
    stage = DIST / "dmg"
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir()
    shutil.copytree(app, stage / "Parrot.app", symlinks=True)
    os.symlink("/Applications", stage / "Applications")
    if dmg.exists():
        dmg.unlink()
    run(["hdiutil", "create", "-volname", "Parrot", "-srcfolder", stage, "-ov", "-format", "UDZO", dmg])
    shutil.rmtree(stage, ignore_errors=True)
    if ident and os.environ.get("APPLE_ID"):
        run(["xcrun", "notarytool", "submit", dmg, "--apple-id", os.environ["APPLE_ID"],
             "--team-id", os.environ["APPLE_TEAM_ID"], "--password", os.environ["APPLE_APP_PASSWORD"], "--wait"])
        run(["xcrun", "stapler", "staple", dmg])
    print("built", dmg)


def windows_package():
    cert = os.environ.get("WINDOWS_CERT_PATH")
    exe = DIST / "Parrot" / "Parrot.exe"
    if cert:
        run(["signtool", "sign", "/f", cert, "/p", os.environ.get("WINDOWS_CERT_PASSWORD", ""), "/tr",
             "http://timestamp.digicert.com", "/td", "sha256", "/fd", "sha256", exe])
    iscc = shutil.which("iscc") or r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
    run([iscc, f"/DAppVersion={__version__}", "packaging/windows/installer.iss"])
    setup = DIST / f"Parrot-Setup-{__version__}.exe"
    if cert:
        run(["signtool", "sign", "/f", cert, "/p", os.environ.get("WINDOWS_CERT_PASSWORD", ""), "/tr",
             "http://timestamp.digicert.com", "/td", "sha256", "/fd", "sha256", setup])
    print("built", setup)


def main():
    if "--skip-tests" not in sys.argv:
        tests()
    if sys.platform == "darwin" and not os.environ.get("APPLE_SIGN_IDENTITY"):
        ident = local_identity()
        if ident:
            os.environ["APPLE_SIGN_IDENTITY"] = ident        # the spec and macos_package() both read it
            print("signing with the local identity:", ident)
    pyinstaller()
    if sys.platform == "darwin":
        macos_package()
    elif sys.platform == "win32":
        windows_package()


if __name__ == "__main__":
    main()
