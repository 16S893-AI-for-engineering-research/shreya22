"""NW-38: tests for scripts/assemble_national_q1.py (committing a national run).

KIND: example + tamper (red/green by corrupting one input).  CANNOT CATCH: errors in the
pipeline itself; only that the committed copy equals what the pipeline hashed.
"""
import gzip
import hashlib
import json
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "scripts"))
import assemble_national_q1 as A  # noqa: E402

SEG = ("structure,origin,dest,passengers,flights,fuel_kg,nox_kg,fuel_lto_kg,fuel_ccd_kg,"
       "NOx_lto_kg,NOx_ccd_kg,fuel_gnd_kg,NOx_gnd_kg\n"
       "p2p,AAA,BBB,10,1,100.5,2.5,10.5,90.0,0.5,2.0,3.0,0.25\n")
SPEC = ("structure,origin,dest,species,phase,kg\n"
        "p2p,AAA,BBB,fuel,LTO,10.5\np2p,AAA,BBB,fuel,CCD,90.0\np2p,AAA,BBB,fuel,GND,3.0\n"
        "p2p,AAA,BBB,NOx,LTO,0.5\np2p,AAA,BBB,NOx,CCD,2.0\np2p,AAA,BBB,NOx,GND,0.25\n")


def _make_run(root, spec=SPEC):
    run = root / "run"
    run.mkdir()
    files = {"segments.csv": SEG, "segment_species.csv": spec, "MODEL.txt": "m",
             "pipeline_totals.json": "{}", "pipeline_totals.csv": "a", "coverage.json": "{}",
             "airport_ground.csv": "a", "fleet_mapping.csv": "a"}
    outputs = {}
    for n, t in files.items():
        (run / n).write_text(t)
        outputs[n] = {"sha256": hashlib.sha256(t.encode()).hexdigest()}
    (run / "manifest.json").write_text(json.dumps({"outputs": outputs, "inputs": {"demand": {"sha256": "x"}}}))
    proxy = root / "proxy"
    proxy.mkdir()
    (proxy / "exposure_proxy.json").write_text("{}")
    return run, proxy


def test_roundtrip_gzip_equals_manifest_hash(tmp_path):
    run, proxy = _make_run(tmp_path)
    out = tmp_path / "out"
    sums = A.assemble(run, proxy, out)
    raw = gzip.open(out / "segments.csv.gz", "rb").read()
    assert raw.decode() == SEG
    assert sums["segments.csv_uncompressed_sha256"] == hashlib.sha256(SEG.encode()).hexdigest()
    assert not (out / "segment_species.csv").exists()
    assert (out / "exposure-proxy" / "exposure_proxy.json").exists()


def test_gzip_is_deterministic(tmp_path):
    run, proxy = _make_run(tmp_path)
    A.assemble(run, proxy, tmp_path / "o1")
    A.assemble(run, proxy, tmp_path / "o2")
    assert (tmp_path / "o1" / "segments.csv.gz").read_bytes() == (tmp_path / "o2" / "segments.csv.gz").read_bytes()


def test_refuses_when_species_file_disagrees_with_segments(tmp_path):
    bad = SPEC.replace("p2p,AAA,BBB,NOx,CCD,2.0", "p2p,AAA,BBB,NOx,CCD,2.1")
    run, proxy = _make_run(tmp_path, spec=bad)
    with pytest.raises(ValueError, match="NOx_ccd_kg"):
        A.assemble(run, proxy, tmp_path / "out")


def test_refuses_when_output_hash_differs_from_manifest(tmp_path):
    run, proxy = _make_run(tmp_path)
    (run / "segments.csv").write_text(SEG.replace("100.5", "100.6"))
    with pytest.raises(ValueError, match="sha256"):
        A.assemble(run, proxy, tmp_path / "out")
