#!/usr/bin/env python3
"""Check that the three published 2 x 2 controller outputs no other term gates
still match the digests recorded for them (stdlib only).

rtl/variant-2x2/run.sh publishes four controller outputs into
layout/variant-2x2/. pnr-report.json is gated by
scripts/ci/check_report_inputs.py, against the synthesized netlist. The other
three had no reader in any hermetic CI term, so any of them could be
regenerated or edited with check:ci green (#479; the GDS: #541). This checker
binds all three, each by its bytes:

  1. efuse_otp_ctrl.def against sta/variant-2x2/sta-100ns.report.json. The
     report already records the DEF's sha256 in
     provenance.input.content_hash; the variant flow's --check compared its
     def_path to the file as a string only. The report must name this DEF
     (def_path, scope "repo") as its "layout" input, so a report timed on
     another file cannot vouch for it.
  2. efuse_otp_ctrl.asbuilt.v against efuse_otp_ctrl.asbuilt.v.sha256, the
     sidecar the driver's write mode publishes beside it (the GDS sidecar
     convention): one sha256sum-format line naming the netlist.
  3. efuse_otp_ctrl.gds against efuse_otp_ctrl.gds.sha256, the sidecar
     layout/pnr.sh publishes beside the filled stream: one sha256sum-format
     line naming the GDS. layout/pnr.sh --check runs the same compare, but
     only after the pinned klt's own --check, so it is not a check:ci term.

Fail closed: a missing output, a missing reference (the STA report, its
content hash, a sidecar) or a malformed one is a defect, not a skip, and
each defect names the file it is about. A clean run names each pair it
checked, so the CI log shows what was gated rather than a count.

scripts/ci/check_ci.sh runs this checker as its "2 x 2 published outputs"
and "8 x 8 published outputs" terms, and rtl/lib/variant_stages.sh runs it
read-only in each variant driver's --check mode. Self-test:
scripts/ci/test_check_variant_outputs.py.

Exit 0 = clean, 1 = defects found.
"""
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

DEF = "layout/variant-2x2/efuse_otp_ctrl.def"
ASBUILT = "layout/variant-2x2/efuse_otp_ctrl.asbuilt.v"
ASBUILT_SHA256 = ASBUILT + ".sha256"
GDS = "layout/variant-2x2/efuse_otp_ctrl.gds"
GDS_SHA256 = GDS + ".sha256"
STA_REPORT = "sta/variant-2x2/sta-100ns.report.json"
HASH_PREFIX = "sha256:"
SHA256SUM_RECORD = re.compile(r"([0-9a-fA-F]{64}) [ *](.+)\n?")


def normalize_hash(value):
    """Drop the optional 'sha256:' prefix so either spelling compares equal."""
    value = value.strip()
    if value.lower().startswith(HASH_PREFIX):
        value = value[len(HASH_PREFIX):]
    return value.lower()


def read_report(path):
    """(report, None) for the JSON object at path, else (None, problem)."""
    if not path.is_file():
        return None, "is missing"
    try:
        report = json.loads(path.read_text())
    except (OSError, ValueError) as e:
        return None, f"is unparseable ({e})"
    if not isinstance(report, dict):
        return None, "top level must be a JSON object"
    return report, None


def variant_paths(variant="variant-2x2"):
    """Published controller paths for a variant directory stem (e.g. variant-2x2, variant-8x8)."""
    def_file = f"layout/{variant}/efuse_otp_ctrl.def"
    asbuilt = f"layout/{variant}/efuse_otp_ctrl.asbuilt.v"
    gds = f"layout/{variant}/efuse_otp_ctrl.gds"
    sta_report = f"sta/{variant}/sta-100ns.report.json"
    return def_file, asbuilt, asbuilt + ".sha256", gds, gds + ".sha256", sta_report


def recorded_def_hash(report, expected_def=DEF):
    """The sha256 the variant STA report records for the published DEF, else
    (None, what keeps the report from vouching for that file)."""
    provenance = report.get("provenance")
    source = provenance.get("input") if isinstance(provenance, dict) else None
    if not isinstance(source, dict) or not isinstance(source.get("content_hash"), str):
        return None, "provenance.input.content_hash must be a string"
    if source.get("role") != "layout":
        return None, f"provenance.input.role is {source.get('role')!r}, not \"layout\""
    if report.get("def_path") != {"path": expected_def, "scope": "repo"}:
        return None, (f"def_path is {report.get('def_path')!r}, not the published "
                      f"{expected_def} with scope \"repo\"")
    return source["content_hash"], None


def recorded_sidecar_hash(path, output):
    """(hash, None) for the digest a sha256sum-format sidecar records for
    OUTPUT's basename, else (None, problem)."""
    if not path.is_file():
        return None, "is missing"
    try:
        text = path.read_text()
    except (OSError, UnicodeDecodeError) as e:
        return None, f"is unreadable ({e})"
    expected = Path(output).name
    record = SHA256SUM_RECORD.fullmatch(text)
    if record is None:
        return None, (f"must hold one sha256sum line, <64 hex digits> and "
                      f"{expected}, got {text!r}")
    digest, filename = record.groups()
    if filename != expected:
        return None, f"names {filename!r}, not {expected}"
    return digest, None


def compare(root, output, reference, recorded, problems):
    """True when output's bytes hash to RECORDED, else False with a defect
    naming output appended to problems."""
    path = root / output
    if not path.is_file():
        problems.append(f"{output}: not present in the tree -- {reference} "
                        f"records its sha256")
        return False
    actual = hashlib.sha256(path.read_bytes()).hexdigest()
    if normalize_hash(recorded) != actual:
        problems.append(f"{output}: sha256 {actual} differs from the digest "
                        f"{reference} records ({recorded.strip()}) -- was one "
                        f"regenerated without the other?")
        return False
    return True


def check(root, variant="variant-2x2"):
    """(problems, checked): for each published output whose bytes match the
    digest its reference records, (output, reference)."""
    root = Path(root)
    problems, checked = [], []
    def_file, asbuilt, asbuilt_sha, gds, gds_sha, sta_report = variant_paths(variant)

    report, problem = read_report(root / sta_report)
    if problem is None:
        recorded, problem = recorded_def_hash(report, expected_def=def_file)
    if problem is not None:
        problems.append(f"{sta_report}: {problem} -- it holds the reference "
                        f"digest for {def_file}")
    elif compare(root, def_file, sta_report, recorded, problems):
        checked.append((def_file, sta_report))

    for output, sidecar in ((asbuilt, asbuilt_sha), (gds, gds_sha)):
        recorded, problem = recorded_sidecar_hash(root / sidecar, output)
        if problem is not None:
            problems.append(f"{sidecar}: {problem} -- it holds the "
                            f"reference digest for {output}")
        elif compare(root, output, sidecar, recorded, problems):
            checked.append((output, sidecar))
    return problems, checked


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", default=".")
    ap.add_argument("--variant", default="variant-2x2")
    args = ap.parse_args(argv)
    problems, checked = check(args.root, variant=args.variant)
    for p in problems:
        print(f"FAIL: {p}")
    if problems:
        return 1
    for output, reference in checked:
        print(f"{reference} -> {output}")
    label = "2 x 2" if args.variant == "variant-2x2" else args.variant.removeprefix("variant-").replace("x", " x ")
    print(f"OK: {len(checked)} published {label} output hash(es) match the "
          f"digests recorded for them")
    return 0


if __name__ == "__main__":
    sys.exit(main())
