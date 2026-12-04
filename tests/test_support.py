"""Updates and problem reports: version comparison, the release feed, and the pre-filled issue link."""
import types

from parrot.backend.core import support


def _resp(status=200, json=None, raise_json=False):
    def _json():
        if raise_json:
            raise ValueError("not json")
        return json
    return types.SimpleNamespace(status_code=status, json=_json)


def test_version_comparison():
    assert support.newer("2.1.0", "2.0.0") and support.newer("v2.0.1", "2.0.0") and support.newer("3", "2.9.9")
    assert not support.newer("2.0.0", "2.0.0") and not support.newer("1.9.9", "2.0.0")
    assert not support.newer("2.0.0-beta", "2.0.0")          # a suffix never counts as newer


def test_release_feed_newer_version_gives_download_page():
    get = lambda url, **k: _resp(200, {"tag_name": "v2.1.0", "html_url": "https://example.org/parrot/releases/tag/v2.1.0"})
    res = support.fetch_release("https://feed", "2.0.0", "https://example.org/parrot", get=get)
    assert res.ok and res.message == "Parrot 2.1.0 is available." and res.url.endswith("/tag/v2.1.0") and res.tag == "2.1.0"
    assert tuple(res) == (True, "Parrot 2.1.0 is available.", res.url)


def test_release_feed_same_version_gives_no_download():
    get = lambda url, **k: _resp(200, {"tag_name": "v2.0.0", "html_url": "https://x"})
    ok, msg, dl = support.fetch_release("https://feed", "2.0.0", get=get)
    assert ok and "latest" in msg and dl == ""


def test_release_feed_without_html_url_falls_back_to_the_releases_page():
    get = lambda url, **k: _resp(200, {"tag_name": "2.2.0"})
    assert support.fetch_release("f", "2.0.0", "https://example.org/parrot/", get=get).url == \
        "https://example.org/parrot/releases/latest"


def test_release_feed_failures_are_reported_not_raised():
    def boom(url, **k):
        raise OSError("no network")
    ok, msg, dl = support.fetch_release("f", "2.0.0", get=boom)
    assert not ok and "offline" in msg and dl == ""
    assert not support.fetch_release("f", "2.0.0", get=lambda u, **k: _resp(404, {})).ok      # private repo / no release
    assert not support.fetch_release("f", "2.0.0", get=lambda u, **k: _resp(200, {})).ok      # empty feed
    assert not support.fetch_release("f", "2.0.0", get=lambda u, **k: _resp(200, raise_json=True)).ok


def test_scrub_removes_home_folder_and_keys():
    text = "loaded /Users/jane/Library/parrot.log key=sk-ant-api03-abcdefghijklmnop and C:\\Users\\jane\\x"
    out = support.scrub(text, home="/Users/jane")
    assert "/Users/jane" not in out and "~/Library/parrot.log" in out
    assert "abcdefghijklmnop" not in out and "sk-a…" in out
    assert "C:\\Users\\jane" not in support.scrub("at C:\\Users\\jane\\x", home="C:\\Users\\jane")
    assert support.scrub("AIzaSyA1234567890abcdefghijklmnop", home="/h") == "AIza…"


def test_scrub_catches_keys_with_no_known_start_and_any_case_of_the_home_folder():
    hexkey = "0123456789abcdef0123456789abcdef"                          # a Mistral / Azure style key
    assert hexkey not in support.scrub(f"request failed with key {hexkey}", home="/h")
    assert "hunter2secret" not in support.scrub("api_key=hunter2secret sent", home="/h")
    assert "Zm9vYmFy" not in support.scrub("Authorization: Zm9vYmFyMTIzNDU2", home="/h")
    out = support.scrub("at c:\\users\\sam\\AppData\\x.log", home="C:\\Users\\Sam")
    assert "sam" not in out.lower() and out.startswith("at ~")
    plain = "2026-12-04 03:25:54.837 INFO app [MainThread] dictation done: total=812ms stt=400ms words=12"
    assert support.scrub(plain, home="/h") == plain                      # an ordinary line is untouched


def test_log_tail_is_last_lines_scrubbed_and_bounded(tmp_path):
    p = tmp_path / "parrot.log"
    p.write_text("\n".join(f"line {i} /Users/jane/x" for i in range(100)) + "\n", encoding="utf-8")
    tail = support.log_tail(p, lines=10, max_chars=10_000)
    assert tail.startswith("line 90") and tail.endswith("line 99 /Users/jane/x".replace("/Users/jane", "/Users/jane"))
    assert tail.count("\n") == 9
    short = support.log_tail(p, lines=50, max_chars=60)
    assert len(short) <= 61 and short.startswith("…") and short.endswith("line 99 /Users/jane/x")
    assert support.log_tail(tmp_path / "missing.log") == ""


def test_log_tail_scrubs_the_real_home(tmp_path, monkeypatch):
    monkeypatch.setattr(support.Path, "home", staticmethod(lambda: tmp_path))
    p = tmp_path / "parrot.log"
    p.write_text(f"opened {tmp_path}/Documents/a.txt\n", encoding="utf-8")
    assert support.log_tail(p) == "opened ~/Documents/a.txt"


def test_issue_url_carries_version_system_and_log():
    url = support.issue_url("https://github.com/o/parrot/", "2.0.0", system="macOS 15.1 (arm64)",
                            log_text="ERROR something broke", packaged=True)
    assert url.startswith("https://github.com/o/parrot/issues/new?title=")
    from urllib.parse import parse_qs, urlsplit
    q = parse_qs(urlsplit(url).query)
    assert q["title"] == ["Problem in Parrot 2.0.0 on macOS 15.1"]
    body = q["body"][0]
    assert "Parrot 2.0.0 (installer)" in body and "macOS 15.1 (arm64)" in body and "ERROR something broke" in body
    assert "**What happened**" in body


def test_issue_url_trims_the_log_to_fit_a_browser():
    big = "\n".join(f"{i:05d} some log line with text" for i in range(2000))
    url = support.issue_url("https://github.com/o/parrot", "2.0.0", system="Windows 11 (x)", log_text=big, packaged=False)
    assert len(url) <= support.MAX_URL
    from urllib.parse import parse_qs, urlsplit
    body = parse_qs(urlsplit(url).query)["body"][0]
    assert "01999 some log line" in body and "00001 some log line" not in body      # the end of the log survives
    assert "Parrot 2.0.0 (source)" in body


def test_issue_url_is_off_without_a_homepage():
    assert support.issue_url("", "2.0.0", log_text="x") == ""


def test_system_summary_is_a_short_line():
    s = support.system_summary()
    assert s and "(" in s and "\n" not in s and len(s) < 80
