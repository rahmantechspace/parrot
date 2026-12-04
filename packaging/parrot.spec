# PyInstaller spec for Parrot (macOS .app and Windows folder build).
#   pyinstaller packaging/parrot.spec --noconfirm --clean
# Use scripts/build.py, which also runs the tests and makes the .dmg / installer.
import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).resolve().parent                      # noqa: F821 (provided by PyInstaller)
SRC = ROOT / "src"
sys.path.insert(0, str(SRC))
from parrot import __version__                              # noqa: E402

IS_MAC = sys.platform == "darwin"
IS_WIN = sys.platform == "win32"

_other_os = "parrot.backend.platform.windows" if IS_MAC else "parrot.backend.platform.macos"
hidden = collect_submodules("parrot", filter=lambda m: not m.startswith(_other_os)) + ["keyring.backends.macOS" if IS_MAC else "keyring.backends.Windows"]
if IS_WIN:
    hidden += collect_submodules("comtypes") + ["win32timezone", "pythoncom", "pywintypes"]
if IS_MAC:
    hidden += ["AppKit", "Quartz", "ApplicationServices", "AVFoundation", "objc"]
# An extension package (parrot_ext, see backend/ai/models/catalog.py) to bundle: the folder that contains it
pathex = [str(SRC)]
EXT = os.environ.get("PARROT_EXT_SRC")
if EXT:
    sys.path.insert(0, EXT)
    pathex.append(EXT)
    hidden += ["parrot_ext"] + collect_submodules("parrot_ext")

excludes = ["tkinter", "matplotlib", "scipy", "pandas", "IPython", "pytest", "torch", "PySide6.QtWebEngineCore",
            "PySide6.QtWebEngineWidgets", "PySide6.Qt3DCore", "PySide6.QtQuick", "PySide6.QtQml",
            "PySide6.QtMultimedia", "PySide6.QtCharts", "PySide6.QtDataVisualization", "PySide6.QtPdf",
            "PySide6.QtBluetooth", "PySide6.QtPositioning", "PySide6.QtSensors", "PySide6.QtSerialPort"]

a = Analysis(                                                # noqa: F821
    [str(SRC / "parrot" / "__main__.py")],
    pathex=pathex,
    datas=[(str(SRC / "parrot" / "assets"), "parrot/assets")],
    hiddenimports=hidden,
    excludes=excludes,
    noarchive=False,
)
pyz = PYZ(a.pure)                                           # noqa: F821

icon = str(ROOT / "packaging" / ("Parrot.icns" if IS_MAC else "parrot.ico"))
exe = EXE(                                                  # noqa: F821
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="Parrot",
    console=False,
    icon=icon if os.path.exists(icon) else None,
    codesign_identity=os.environ.get("APPLE_SIGN_IDENTITY") or None,
    entitlements_file=str(ROOT / "packaging" / "macos" / "entitlements.plist") if IS_MAC else None,
    version=str(ROOT / "packaging" / "windows" / "version_info.txt") if IS_WIN else None,
)
coll = COLLECT(exe, a.binaries, a.datas, name="Parrot")      # noqa: F821

if IS_MAC:
    app = BUNDLE(                                           # noqa: F821
        coll,
        name="Parrot.app",
        icon=icon if os.path.exists(icon) else None,
        bundle_identifier="app.heyparrot.desktop",
        version=__version__,
        info_plist={
            "CFBundleName": "Parrot",
            "CFBundleDisplayName": "Parrot",
            "CFBundleShortVersionString": __version__,
            "CFBundleVersion": __version__,
            "LSUIElement": True,                            # menu-bar app: no Dock icon unless a window is open
            "LSMinimumSystemVersion": "13.0",                # the bundled Qt 6.11 needs macOS 13
            "NSHighResolutionCapable": True,
            "NSMicrophoneUsageDescription": "Parrot listens while you dictate so it can type what you say.",
            "NSAppleEventsUsageDescription": "Parrot works with Excel and other apps when you ask it to.",
            "NSScreenCaptureUsageDescription": "Parrot looks at the window you're in when you ask about your screen.",
            "NSHumanReadableCopyright": "© Rahman",
        },
    )
