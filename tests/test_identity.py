"""The app's permanent ID is the same wherever it is written."""

import re
from pathlib import Path

import parrot

ROOT = Path(__file__).resolve().parents[1]


def test_the_bundle_id_is_ours_and_the_same_in_every_build():
    assert parrot.APP_ID == "app.heyparrot.desktop"            # heyparrot.app, never to change after release
    spec = (ROOT / "packaging" / "parrot.spec").read_text()
    assert re.search(r'bundle_identifier="([^"]+)"', spec).group(1) == parrot.APP_ID
    dev = (ROOT / "scripts" / "make_dev_app.py").read_text()
    assert re.search(r'"CFBundleIdentifier": "([^"]+)"', dev).group(1) == parrot.APP_ID + ".dev"
    sources = [p for p in (ROOT / "src").rglob("*.py")] + [ROOT / "packaging" / "parrot.spec"]
    old = [p.name for p in sources if "com.parrot.voice" in p.read_text() and p.name != "__init__.py"]
    assert old == []                                           # only the clean-up of the old login entry names it
