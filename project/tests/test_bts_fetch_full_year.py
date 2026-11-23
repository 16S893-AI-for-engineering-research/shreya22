"""
NW-39: full-year 2019 fetch support in bts_fetch.

Scientific contract / mistakes each test should catch
-----------------------------------------------------
1. T-100 needs the same cookie session for GET and POST (live BTS returns an
   HTML page, not a zip, to a cookie-less POST).  Mistake caught: a fetch that
   works against mocks but gets HTML live.
2. T-100 output file name is t100_YYYY_MM.csv (what the committed manifest and
   every consumer already use).  Mistake caught: a second naming scheme that
   silently leaves the cache with duplicate/unreferenced files.
3. DB1B quarters are cached as the raw PREZIP zip, DB1BMarket_YYYY_Q.zip,
   byte-for-byte (the Q1 convention; db1b.read_market reads zips).  Mistake
   caught: re-zipping/extracting 1.6 GB CSVs, or hashing different bytes than
   BTS served.
4. update_manifest MERGES: existing entries (hash, date, URL) are untouched,
   new files are added, and a changed existing file is an error, not a silent
   rewrite.  Mistake caught: overwriting the committed manifest and losing the
   Q1 hashes.
5. The CLI skips files already in the cache, so it can never modify them, and
   returns non-zero if any download failed (no silent partial year).
No network access anywhere in this file.
"""
from __future__ import annotations

import io
import json
import pathlib
import sys
import zipfile
from unittest import mock

import pytest

_SRC = pathlib.Path(__file__).resolve().parent.parent / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

import bts_fetch  # noqa: E402
from bts_fetch import (  # noqa: E402
    ManifestMismatchError,
    fetch_db1b_market_zip,
    fetch_t100_segment,
    update_manifest,
    verify_manifest,
    write_manifest,
)

_HTML = b"""<html><form>
<input type="hidden" name="__VIEWSTATE" value="vs" />
<input type="hidden" name="__VIEWSTATEGENERATOR" value="g" />
<input type="hidden" name="__EVENTVALIDATION" value="ev" />
<input type="checkbox" name="PASSENGERS" /><input type="checkbox" name="MONTH" />
</form></html>"""
_CSV = b"PASSENGERS,MONTH\n1.0,4\n"


def _zip(members: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for k, v in members.items():
            zf.writestr(k, v)
    return buf.getvalue()


def _resp(body: bytes, ct: str = "application/zip"):
    r = mock.MagicMock()
    r.read.return_value = body
    r.headers = {"Content-Type": ct}
    r.getheader.return_value = ct
    return r


# ── 1. T-100 cookie session ────────────────────────────────────────────────

def test_t100_get_and_post_share_one_cookie_opener(tmp_path):
    """Kind: example. Tolerance: none (identity).
    Cannot catch: an opener that is shared but never stores cookies.
    GET and POST must be issued through the SAME opener object (one CookieJar)."""
    opener = object()
    seq = [_resp(_HTML, "text/html"), _resp(_zip({"Documentation.csv": b"d\n", "x.csv": _CSV}))]
    with mock.patch("bts_fetch._open_url", side_effect=seq) as m, mock.patch("time.sleep"):
        fetch_t100_segment(2019, 4, tmp_path, _opener_factory=lambda: opener)
    assert m.call_count == 2
    assert m.call_args_list[0][1].get("opener") is opener
    assert m.call_args_list[1][1].get("opener") is opener


def test_t100_default_opener_is_a_real_cookie_jar(tmp_path):
    """Kind: example. Tolerance: none.
    Cannot catch: a cookie jar that is created but not attached to the opener.
    Default (no factory) must build the cookie-jar opener, not a cookie-less call."""
    seen = []

    def fake_open(url, data=None, timeout=300, opener=None):
        seen.append(opener)
        return _resp(_HTML, "text/html") if data is None else _resp(_zip({"x.csv": _CSV}))

    with mock.patch("bts_fetch._open_url", side_effect=fake_open), mock.patch("time.sleep"):
        fetch_t100_segment(2019, 4, tmp_path)
    assert seen[0] is not None and seen[0] is seen[1]
    assert hasattr(seen[0], "jar")


def test_t100_html_response_raises_clear_error_not_badzipfile(tmp_path):
    """Kind: negative. Tolerance: none.
    Cannot catch: a server that returns a *corrupt* zip with valid magic.
    The live failure was an HTML page; it must surface as ValueError naming the
    content type, and nothing must be written."""
    seq = [_resp(_HTML, "text/html")] + [_resp(b"<html>nope</html>", "text/html")] * 10
    with mock.patch("bts_fetch._open_url", side_effect=seq), mock.patch("time.sleep"):
        with pytest.raises(ValueError, match="text/html"):
            fetch_t100_segment(2019, 4, tmp_path)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("month", [1, 4, 9, 12])
def test_t100_output_name_is_zero_padded_month(tmp_path, month):
    """Kind: property over months. Tolerance: none (exact string).
    Cannot catch: wrong file content for the name."""
    seq = [_resp(_HTML, "text/html"), _resp(_zip({"x.csv": _CSV}))]
    with mock.patch("bts_fetch._open_url", side_effect=seq), mock.patch("time.sleep"):
        p = fetch_t100_segment(2019, month, tmp_path)
    assert p.name == f"t100_2019_{month:02d}.csv"
    assert p.read_bytes() == _CSV


# ── 3. DB1B raw zip ────────────────────────────────────────────────────────

@pytest.mark.parametrize("q", [1, 2, 3, 4])
def test_db1b_zip_saved_byte_identical_with_cache_name(tmp_path, q):
    """Kind: property over quarters. Tolerance: none (byte equality).
    Cannot catch: BTS serving a wrong-quarter file (URL test covers the quarter)."""
    body = _zip({"Origin_and_Destination_Survey_DB1BMarket_2019_%d.csv" % q: b"a,b\n1,2\n", "readme.html": b"r"})
    with mock.patch("bts_fetch._open_url", return_value=_resp(body)) as m:
        p = fetch_db1b_market_zip(2019, q, tmp_path)
    assert p.name == f"DB1BMarket_2019_{q}.zip"
    assert p.read_bytes() == body
    assert m.call_args[0][0].endswith(f"DB1BMarket_2019_{q}.zip")


def test_db1b_zip_rejects_non_zip_and_writes_nothing(tmp_path):
    """Kind: negative. Tolerance: none.
    Cannot catch: a truncated zip with valid magic (testzip covers that below)."""
    with mock.patch("bts_fetch._open_url", return_value=_resp(b"<html>err</html>", "text/html")), \
            mock.patch("time.sleep"):
        with pytest.raises(ValueError, match="Expected a ZIP response"):
            fetch_db1b_market_zip(2019, 2, tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_db1b_zip_rejects_truncated_zip(tmp_path):
    """Kind: negative. Tolerance: none.
    Cannot catch: corruption that preserves the zip's CRCs (impossible in practice)."""
    body = _zip({"a.csv": b"x" * 5000})
    bad = body[:-40]  # drop the end-of-central-directory
    with mock.patch("bts_fetch._open_url", return_value=_resp(bad)), mock.patch("time.sleep"):
        with pytest.raises(ValueError):
            fetch_db1b_market_zip(2019, 3, tmp_path)
    assert list(tmp_path.iterdir()) == []


# ── 4. manifest merge ──────────────────────────────────────────────────────

def _mk(cache: pathlib.Path, name: str, content: bytes) -> pathlib.Path:
    cache.mkdir(parents=True, exist_ok=True)
    p = cache / name
    p.write_bytes(content)
    return p


def test_update_manifest_preserves_existing_entries_exactly(tmp_path):
    """Kind: metamorphic (adding a file leaves old entries byte-identical). Tolerance: none.
    Cannot catch: wrong hash for the NEW file (covered by verify_manifest below)."""
    cache = tmp_path / "bts-cache"
    old = _mk(cache, "a.csv", b"old\n")
    man = tmp_path / "bts-manifest.json"
    write_manifest({str(old): "u/a"}, man)
    before = json.loads(man.read_text())
    # forge an old retrieval date so that "re-stamping today" would be detected
    before["files"]["a.csv"]["retrieval_date"] = "2026-10-15"
    man.write_text(json.dumps(before, indent=2, sort_keys=True))
    new = _mk(cache, "b.csv", b"new\n")
    # pass the OLD file again too (as the CLI does for cached files): its
    # entry, including the original retrieval_date, must survive untouched
    update_manifest({str(new): "u/b", str(old): "u/a"}, man)
    after = json.loads(man.read_text())
    assert after["files"]["a.csv"] == before["files"]["a.csv"]
    assert set(after["files"]) == {"a.csv", "b.csv"}
    assert after["base_dir"] == before["base_dir"]
    verify_manifest(man)


def test_update_manifest_creates_when_absent(tmp_path):
    """Kind: example. Tolerance: none. Cannot catch: merge of two non-empty manifests."""
    cache = tmp_path / "bts-cache"
    p = _mk(cache, "a.csv", b"1\n")
    man = tmp_path / "m.json"
    update_manifest({str(p): "u"}, man)
    verify_manifest(man)


def test_update_manifest_refuses_to_rewrite_changed_existing_file(tmp_path):
    """Kind: negative. Tolerance: none.
    Cannot catch: a changed file that is not re-listed in the call."""
    cache = tmp_path / "bts-cache"
    p = _mk(cache, "a.csv", b"old\n")
    man = tmp_path / "m.json"
    write_manifest({str(p): "u"}, man)
    p.write_bytes(b"CHANGED\n")
    with pytest.raises(ManifestMismatchError):
        update_manifest({str(p): "u"}, man)
    assert json.loads(man.read_text())["files"]["a.csv"]["byte_size"] == 4  # untouched


def test_update_manifest_same_file_twice_is_idempotent(tmp_path):
    """Kind: property (idempotence). Tolerance: none (byte equality of manifest text).
    Cannot catch: nondeterminism across days (date of FIRST retrieval is kept)."""
    cache = tmp_path / "bts-cache"
    p = _mk(cache, "a.csv", b"x\n")
    man = tmp_path / "m.json"
    update_manifest({str(p): "u"}, man)
    t1 = man.read_text()
    update_manifest({str(p): "u"}, man)
    assert man.read_text() == t1


# ── 5. CLI --all: skip cached, sequential, honest exit code ────────────────

def _run_main(tmp_path, argv, db1b=None, t100=None, lookup=None):
    cache = tmp_path / "data" / "bts-cache"
    man = tmp_path / "data" / "bts-manifest.json"
    with mock.patch("bts_fetch.fetch_db1b_market_zip", side_effect=db1b), \
            mock.patch("bts_fetch.fetch_t100_segment", side_effect=t100), \
            mock.patch("bts_fetch.fetch_aircraft_lookup", side_effect=lookup), \
            mock.patch("bts_fetch.fetch_db1b_market", side_effect=AssertionError("legacy extractor must not be used")), \
            mock.patch("bts_fetch._open_url", side_effect=AssertionError("network access in test")), \
            mock.patch("time.sleep"):
        rc = bts_fetch.main(["--dest", str(cache), "--manifest", str(man), *argv])
    return rc, cache, man


def test_cli_all_skips_cached_files_and_never_touches_them(tmp_path):
    """Kind: metamorphic (pre-existing files => fewer fetches, same bytes). Tolerance: none.
    Cannot catch: skipping a cached file that is actually corrupt (manifest verify does)."""
    cache = tmp_path / "data" / "bts-cache"
    q1 = _mk(cache, "DB1BMarket_2019_1.zip", b"Q1-ORIGINAL")
    m1 = _mk(cache, "t100_2019_01.csv", b"M1-ORIGINAL")
    calls = {"db": [], "t": []}

    def db(y, q, d):
        calls["db"].append(q)
        return _mk(pathlib.Path(d), f"DB1BMarket_{y}_{q}.zip", b"Q%d" % q)

    def t(y, m, d):
        calls["t"].append(m)
        return _mk(pathlib.Path(d), f"t100_{y}_{m:02d}.csv", b"M%d" % m)

    lk = lambda d: _mk(pathlib.Path(d), "L_AIRCRAFT_TYPE.csv", b"L")  # noqa: E731
    rc, _, man = _run_main(tmp_path, ["--all"], db, t, lk)
    assert rc == 0
    assert calls["db"] == [2, 3, 4]
    assert calls["t"] == list(range(2, 13))
    assert q1.read_bytes() == b"Q1-ORIGINAL" and m1.read_bytes() == b"M1-ORIGINAL"
    files = json.loads(man.read_text())["files"]
    assert "DB1BMarket_2019_1.zip" in files and "t100_2019_12.csv" in files
    verify_manifest(man)


def test_cli_all_returns_nonzero_when_any_download_fails(tmp_path):
    """Kind: negative. Tolerance: none.
    Cannot catch: a failure that is swallowed AND still returns 0 for other reasons."""
    def db(y, q, d):
        if q == 3:
            raise OSError("boom")
        return _mk(pathlib.Path(d), f"DB1BMarket_{y}_{q}.zip", b"Q%d" % q)

    t = lambda y, m, d: _mk(pathlib.Path(d), f"t100_{y}_{m:02d}.csv", b"M")  # noqa: E731
    lk = lambda d: _mk(pathlib.Path(d), "L_AIRCRAFT_TYPE.csv", b"L")  # noqa: E731
    rc, cache, man = _run_main(tmp_path, ["--all"], db, t, lk)
    assert rc != 0
    assert "DB1BMarket_2019_3.zip" not in json.loads(man.read_text())["files"]


def test_cli_all_never_keeps_a_manifest_entry_dropped(tmp_path):
    """Kind: regression (the old main() overwrote the manifest). Tolerance: none.
    Cannot catch: loss of entries for files that are not in the cache any more."""
    cache = tmp_path / "data" / "bts-cache"
    other = _mk(cache, "ourairports_airports.csv", b"airports")
    man = tmp_path / "data" / "bts-manifest.json"
    write_manifest({str(other): "u/o"}, man)
    db = lambda y, q, d: _mk(pathlib.Path(d), f"DB1BMarket_{y}_{q}.zip", b"Q")  # noqa: E731
    t = lambda y, m, d: _mk(pathlib.Path(d), f"t100_{y}_{m:02d}.csv", b"M")  # noqa: E731
    lk = lambda d: _mk(pathlib.Path(d), "L_AIRCRAFT_TYPE.csv", b"L")  # noqa: E731
    rc, _, man = _run_main(tmp_path, ["--all"], db, t, lk)
    assert "ourairports_airports.csv" in json.loads(man.read_text())["files"]
