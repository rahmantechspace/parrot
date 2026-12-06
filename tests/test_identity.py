"""The app's permanent ID is the same wherever it is written."""

import re
from pathlib import Path

import parrot

ROOT = Path(__file__).resolve().parents[1]


def test_the_bundle_id_is_ours_and_the_same_in_every_build():
    assert parrot.APP_ID == "app.heyparrot.desktop"            # heyparrot.app, never to change after release
    spec = (ROOT / "packaging" / "parrot.spec").read_text(encoding="utf-8")
    assert re.search(r'bundle_identifier="([^"]+)"', spec).group(1) == parrot.APP_ID
    dev = (ROOT / "scripts" / "make_dev_app.py").read_text(encoding="utf-8")
    assert re.search(r'"CFBundleIdentifier": "([^"]+)"', dev).group(1) == parrot.APP_ID + ".dev"
    sources = [p for p in (ROOT / "src").rglob("*.py")] + [ROOT / "packaging" / "parrot.spec"]
    old = [p.name for p in sources if "com.parrot.voice" in p.read_text(encoding="utf-8") and p.name != "__init__.py"]
    assert old == []                                           # only the clean-up of the old login entry names it


def test_the_rule_for_main_asks_for_the_test_jobs_that_exist():
    """A required check under a name no workflow reports would block every merge into main for ever."""
    import json
    rule = json.loads((ROOT / ".github" / "rulesets" / "protect-main.json").read_text(encoding="utf-8"))
    assert rule["enforcement"] == "active" and rule["conditions"]["ref_name"]["include"] == ["~DEFAULT_BRANCH"]
    kinds = {r["type"]: r.get("parameters", {}) for r in rule["rules"]}
    assert {"deletion", "non_fast_forward", "pull_request", "required_status_checks"} <= set(kinds)
    assert kinds["pull_request"]["required_approving_review_count"] == 0      # one maintainer: no lock-out
    wanted = {c["context"] for c in kinds["required_status_checks"]["required_status_checks"]}
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert wanted == set(re.findall(r"^    name: (.+)$", ci, re.M))
