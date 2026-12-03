"""
NW-64 tests: the generated blocks and the committed page / data/results outputs (src/results_page.py, scripts/run_results.py).

Scientific contract (written before the implementation)
-------------------------------------------------------
* The page is hand-written HTML with generated blocks between marker comments.  splice() replaces the blocks and nothing else:
  text outside the markers is returned byte for byte; a block missing from either side raises (a stale page cannot pass).
* Wording (ADR 0013): generated text never uses 'exposure' or 'health' except inside an explicit negation or as the name of the later
  quantity; every air-quality number is called proxy.
* Committed outputs are reproducible: running the script again changes nothing (``--check``), figures are byte-stable.
* Table cells are the numbers of the committed data, recomputed here from the raw files (never from the code under test).
* No author voice: every paragraph outside the generated blocks is a status notice, a provenance sentence, a list item of the
  limitations, or an author placeholder; the NW-63 spot exists and is marked.
Mistakes caught: splice dropping text, a block silently not generated, 'exposure' claimed for a proxy, table value drifting from the data,
a stale committed figure, the nested-list markup error, a missing page link or limitation.
"""
from __future__ import annotations

import html
import json
import pathlib
import re
import sys
from html.parser import HTMLParser

import pandas as pd
import pytest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[0] / "src"))
sys.path.insert(0, str(HERE.parents[0] / "scripts"))
import results_page as RP  # noqa: E402
import run_results as RR  # noqa: E402

ROOT = HERE.parents[1]
PAGE = ROOT / "project-results.html"
OUT = ROOT / "data" / "results"
DATA = ROOT / "data"


# ── splice ─────────────────────────────────────────────────────────────────────────────────────────────────
def test_splice_replaces_only_blocks_and_keeps_everything_else_byte_for_byte():
    page = "<p>keep  me\n\t</p>\n<!-- BEGIN:a -->old<!-- END:a -->\n<p>mid</p>\n<!-- BEGIN:b-c -->\n\n<!-- END:b-c -->\ntail"
    out = RP.splice(page, {"a": "<i>A</i>", "b-c": "B"})
    assert out == "<p>keep  me\n\t</p>\n<!-- BEGIN:a -->\n<i>A</i>\n<!-- END:a -->\n<p>mid</p>\n<!-- BEGIN:b-c -->\nB\n<!-- END:b-c -->\ntail"
    assert RP.splice(out, {"a": "<i>A</i>", "b-c": "B"}) == out                      # idempotent


def test_splice_refuses_missing_extra_and_duplicate_blocks():
    page = "<!-- BEGIN:a -->x<!-- END:a -->"
    with pytest.raises(ValueError, match="not generated"):
        RP.splice(page, {})
    with pytest.raises(ValueError, match="not in the page"):
        RP.splice(page, {"a": "1", "zzz": "2"})
    with pytest.raises(ValueError, match="duplicate"):
        RP.splice(page + page, {"a": "1"})


# ── wording ────────────────────────────────────────────────────────────────────────────────────────────────
def test_check_wording_accepts_negations_and_rejects_bare_claims():
    RP.check_wording("<p>The proxy is not exposure and not health burden.</p>")
    RP.check_wording("population-weighted exposure (ADR 0003) replaces it")
    for bad in ("<p>Hub-and-spoke raises exposure by 37%.</p>", "<p>the health impact of the network</p>", "proxy results show lower exposure at 12 airports"):
        with pytest.raises(ValueError, match="exposure|health"):
            RP.check_wording(bad)


# ── committed page and outputs ─────────────────────────────────────────────────────────────────────────────
class _Collect(HTMLParser):
    def __init__(self):
        super().__init__()
        self.stack, self.errors, self.ids, self.imgs, self.links, self.text_in = [], [], [], [], [], []
        self.tables = 0
        self.uls = []

    VOID = {"meta", "link", "br", "img", "hr", "input"}

    def handle_starttag(self, tag, attrs):
        d = dict(attrs)
        if tag == "img":
            self.imgs.append(d)
        if tag == "a" and "href" in d:
            self.links.append(d["href"])
        if "id" in d:
            self.ids.append(d["id"])
        if tag == "table":
            self.tables += 1
        if tag == "ul":
            self.uls.append(len([t for t in self.stack if t == "ul"]))
        if tag not in self.VOID:
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if tag in self.VOID:
            return
        if self.stack and self.stack[-1] == tag:
            self.stack.pop()
        else:
            self.errors.append(f"</{tag}> with stack top {self.stack[-1] if self.stack else None}")


@pytest.fixture(scope="module")
def page():
    return PAGE.read_text(encoding="utf-8")


def test_page_is_well_formed_has_no_nested_lists_and_unique_ids(page):
    c = _Collect()
    c.feed(page)
    assert not c.errors and not c.stack, (c.errors, c.stack)
    assert max(c.uls) == 0                                                          # no <ul> inside a <ul>
    assert len(c.ids) == len(set(c.ids))


def test_every_image_has_alt_text_dimensions_and_an_existing_file_and_figure_links_resolve(page):
    c = _Collect()
    c.feed(page)
    assert len(c.imgs) == 8                                                          # 6 generated + 2 proxy-gap figures (ADR 0019)
    for im in c.imgs:
        assert len(im["alt"]) > 60
        assert (ROOT / im["src"]).is_file() and im["width"].isdigit() and im["height"].isdigit()
        assert (ROOT / im["src"]).with_suffix(".svg").is_file()
    for href in c.links:
        if href.startswith(("http", "#")):
            continue
        assert (ROOT / href.split("#")[0]).exists(), href
    # every air-quality figure alt text names the proxy; the structure of the alt text is descriptive, not interpretive
    for im in c.imgs:
        if any(k in im["src"] for k in ("heatmap", "totals", "tradeoff", "airport", "sensitivity", "proxy-gap")):
            assert "proxy" in im["alt"].lower()


def test_nav_links_the_page_and_the_page_has_the_nav_slot(page):
    nav = (ROOT / "js" / "project-nav.js").read_text()
    assert '{ href: "project-results.html", label: "Interim results" }' in nav
    assert 'id="project-subnav"' in page and "js/project-nav.js" in page and "js/layout.js" in page


def test_no_author_voice_outside_generated_blocks(page):
    """Outside generated blocks every <p> is a factual paragraph or an author placeholder; the placeholders say who writes them; the
    NW-63 spot exists and now states its outcome (ADR 0019: the fix is a sensitivity, not adopted)."""
    outside = RP.BLOCK.sub("", page)
    paras = re.findall(r"<p([^>]*)>(.*?)</p>", outside, flags=re.S)
    todo = [t for a, t in paras if "author-todo" in a]
    assert len(todo) >= 7 and all(t.strip().startswith("[") and t.strip().endswith("]") for t in todo)
    assert sum("[Author:" in t for t in todo) >= 6
    assert not any("NW-63 OUTCOME" in t for t in todo)                               # placeholder replaced by the outcome
    spot = page.split('id="band-edge-outcome"')[1]
    assert "Outcome (NW-63)" in spot and "not adopted" in spot
    for a, t in paras:
        if "author-todo" in a:
            continue
        low = re.sub(r"<[^>]+>", " ", t).lower()
        assert not re.search(r"\bwe (find|found|show|conclude)|\bour (result|finding)|\bsuggests?\b|\bdemonstrates?\b|\bimplies\b", low), low[:80]
    assert 'id="band-edge-outcome"' in page


def test_limitations_cover_every_required_item(page):
    lim = page.split('id="limitations"')[1]
    low = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", lim))).lower().replace("\xa0", " ")
    for must in ("adr 0013", "transport", "chemistry", "cruise", "adr 0007", "adr 0009", "band edge", "nw-63", "adr 0016", "average attribution",
                 "adr 0015", "observed fleet", "nw-45", "open-data", "fuel model against t-100", "0.68", "t-100 reference"):
        assert must in low, must


def test_committed_outputs_are_up_to_date_and_deterministic():
    """Running the script again changes nothing: figures, CSVs, inputs.json and the generated page blocks are byte-identical to what is
    committed (a stale figure or table fails here)."""
    files, new_page = RR.build(ROOT, OUT, PAGE.read_text(encoding="utf-8"))
    stale = [n for n, b in files.items() if not (OUT / n).exists() or (OUT / n).read_bytes() != b]
    assert not stale, stale
    assert new_page == PAGE.read_text(encoding="utf-8")


# ── numbers on the page are the data's ─────────────────────────────────────────────────────────────────────
def _cells(page, table_idx):
    tabs = re.findall(r"<table.*?</table>", page, flags=re.S)
    rows = re.findall(r"<tr>(.*?)</tr>", tabs[table_idx], flags=re.S)
    return [[re.sub(r"<[^>]+>", "", c).strip() for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", r, flags=re.S)] for r in rows]


def test_totals_table_rows_equal_independent_sums(page):
    """Table 2 (after the provenance table): flights, fuel, NOx, proxy per network, from segments.csv.gz and the proxy CSV summed here."""
    rows = _cells(page, 1)
    assert [r[0] for r in rows[1:]] == ["point-to-point", "hybrid, fuel-led rule", "hybrid, both-axes rule", "hub-and-spoke"]
    seg = pd.read_csv(DATA / "national-2019q1" / "gauge-observed" / "segments.csv.gz").groupby("structure")[["flights", "fuel_kg", "nox_kg"]].sum()
    px = pd.read_csv(DATA / "national-2019q1" / "gauge-observed" / "exposure-proxy" / "exposure_proxy_by_structure.csv")
    px = px[(px.species == "NOx") & (px.radius_km == 25)].set_index("structure").proxy_kg_person
    p, h = rows[1], rows[4]
    assert float(p[2].replace(",", "")) == pytest.approx(seg.loc["p2p", "fuel_kg"] / 1e9, abs=5e-4)
    assert float(h[2].replace(",", "")) == pytest.approx(seg.loc["hub_spoke", "fuel_kg"] / 1e9, abs=5e-4)
    assert float(h[3].rstrip("%")) == pytest.approx(100 * (seg.loc["hub_spoke", "fuel_kg"] / seg.loc["p2p", "fuel_kg"] - 1), abs=5e-3)
    assert float(h[7].rstrip("%")) == pytest.approx(100 * (px["hub_spoke"] / px["p2p"] - 1), abs=5e-3)
    hyb = json.loads((DATA / "hybrid" / "results.json").read_text())["runs"]["observed_fuel_led"]["hybrid_vs_p2p"]
    assert float(rows[2][3].rstrip("%")) == pytest.approx(100 * hyb["fuel_kg"], abs=5e-3)
    assert float(rows[2][7].rstrip("%")) == pytest.approx(100 * hyb["proxy_NOx_R25"], abs=5e-3)


def test_threshold_note_equals_the_committed_rule_file(page):
    spec = json.loads((DATA / "conditions" / "hybrid_rules" / "observed_fuel_led.json").read_text())
    thr = [c["threshold"] for l in spec["leaves"] if not l["nonstop"] for c in l["if"] if c["feature"] == "distance_nm"][0]
    assert f"{thr:,.0f} nm" in re.sub(r"<[^>]+>", "", page)


def test_every_air_quality_figure_title_and_axis_in_the_committed_svgs_says_proxy():
    for name in ("fig-totals", "fig-airport-map", "fig-heatmap-observed", "fig-heatmap-responsive", "fig-tradeoff", "fig-sensitivity"):
        svg = (OUT / f"{name}.svg").read_text(encoding="utf-8")
        text = " ".join(re.findall(r"<text[^>]*>(.*?)</text>", svg, flags=re.S))
        assert "proxy" in text.lower(), name
        assert not re.search(r"exposure|health", text, flags=re.I), name                 # figures never claim either (ADR 0013)
