"""Shared fixture harness for the sim/* summarizer self-tests that run a
summarizer over copies of a committed record's reports: strict JSON loading,
the newest committed record, the hollow-report mutations and the temp-dir
copy-mutate-run case. One definition for the three corner-bench self-tests
(sim/program-select, sim/sense-margin, sim/corner-verification), whose
hand-held copies had drifted.

The two synthetic-corner sense self-tests (sim/lib/test_sense_decision.py and
sim/sense-breakeven/test_summarize.py) share the rest, which needs no committed
record: one synthetic corner reading, the sense-breakeven report set, and the
bench_record-mocked main() runner that hands a summarizer a report dict and
returns the record it writes.

Imported, never run (no test_ prefix, so unittest discovery never treats it as a
test module). The mocked runner patches bench_record, so sim/lib must be on
sys.path before this module is imported -- the same insert the snippet below
already makes.

`python3 -I` (how scripts/ci/check_ci.sh invokes each self-test) keeps the
script's own directory off sys.path, so a self-test imports this with an
explicit path insert, the same way the summarizers import bench_record:

    import os
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                    "..", "lib"))
    import summarize_fixture  # noqa: E402
"""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import bench_record


def reject_constant(token):
    raise ValueError(f"invalid JSON number: {token}")


def load_json(path):
    """Parse a JSON file, refusing NaN/Infinity: the fixture must be plain JSON."""
    with open(path) as f:
        return json.load(f, parse_constant=reject_constant)


def newest_record(records_dir):
    """The newest records/<stamp>-<rev> directory holding a record.json."""
    stamps = sorted(d for d in os.listdir(records_dir)
                    if os.path.isfile(os.path.join(records_dir, d, "record.json")))
    if not stamps:
        raise unittest.SkipTest("no committed record under %s" % records_dir)
    return os.path.join(records_dir, stamps[-1])


def empty_corners(rep):
    """A report that came back present but measured nothing.

    `corner_count` is left as klt declared it, so the report contradicts
    itself -- the shape the summarizer's cross-check is aimed at.
    """
    rep["corners"] = []


def empty_corners_and_count(rep):
    """The same, self-consistently: no corners and none declared."""
    rep["corners"] = []
    rep["corner_count"] = 0


SENSE_VDD = 3.3


def sense_corner(proc, temp, vdd, sbl, sref, cp, cn, so):
    """One synthetic sense-bench corner: the five measurements the two sense
    summarizers read, under one process / temperature / supply."""
    ms = [{"name": n, "value": v} for n, v in
          (("v_sbl", sbl), ("v_sref", sref), ("v_cp", cp), ("v_cn", cn), ("v_sense_out", so))]
    return {"process": proc, "temperature_c": temp, "supply_v": {"vdd33": vdd}, "measurements": ms}


def good_sense_corner(proc="tt"):
    """One resolved corner reading the programmed bit."""
    return sense_corner(proc, 25, SENSE_VDD, 1.0, 0.9, SENSE_VDD, 0.0, SENSE_VDD)


def breakeven_reports(by_ohm, rref=400):
    """The report set sim/sense-breakeven/summarize.py requests: per swept fuse
    resistance, an ideal-reference and a physical-reference report over the
    same corners.

    by_ohm: {rfuse in ohm, spelled as --rfuse spells it: corner list}; rref is
    the --rref the ideal reports were run against.
    """
    reports = {}
    for o, cs in by_ohm.items():
        reports["ideal_rf%s_rr%g" % (o, rref)] = {"corners": cs}
        reports["phys_rf%s_rrphys" % o] = {"corners": cs}
    return reports


def run_sense_main(mod, argv, reports):
    """Drive one sense summarizer's main() with bench_record mocked; return the
    record it writes.

    The record is written before any incomplete-set SystemExit, so both benches
    are covered by the same catch. collect_env returns its report, which
    sim/sense-margin/summarize.py needs and sim/sense-breakeven discards, and
    stdout is swallowed so an incomplete-set notice is not the suite's to print.
    """
    out = {}
    with mock.patch.object(sys, "argv", argv), \
            mock.patch.object(bench_record, "add_common_args", lambda ap: None), \
            mock.patch.object(bench_record, "load_reports", lambda d, stems: reports), \
            mock.patch.object(bench_record, "pvt_axes", lambda r: (["tt"], [25], [{"vdd33": SENSE_VDD}])), \
            mock.patch.object(bench_record, "collect_env", lambda rep, *a: rep), \
            mock.patch.object(bench_record, "header", lambda *a: {}), \
            mock.patch.object(bench_record, "write_record", lambda d, rec: out.update(rec)), \
            contextlib.redirect_stdout(io.StringIO()):
        try:
            mod.main()
        except SystemExit:
            pass
    return out


def run_summarize_case(case, summarize, src, stems, default_args, *, prefix,
                       drop=(), edit=None, edits=(), extra=None, args=None,
                       raw=False):
    """Copy a committed record's reports into a temp dir, optionally mutate
    some, run the summarizer over the copy and read its record.json back.

    case          the TestCase, for addCleanup of the temp dir;
    summarize     the summarize.py to run under `python3 -I`;
    src           the committed record directory the reports are copied from;
    stems         the request stems the copied set is named by;
    default_args  the provenance arguments, used when `args` is not given;
    prefix        the temp directory's mkdtemp prefix;
    drop          stems whose reports are left out of the copy;
    edit          one (stem, mutate) pair; `edits` an iterable of them;
    extra         (source stem, new stem, mutate): one more report under a
                  stem the request list does not name, copied from `source
                  stem` and then mutated;
    args          replaces default_args for this run;
    raw           return record.json's bytes instead of its parsed dict.

    Returns (completed process, record dict, raw bytes or None when no
    record.json was written).
    """
    rec = tempfile.mkdtemp(prefix=prefix)
    case.addCleanup(shutil.rmtree, rec, True)
    copies = [(s, s) for s in stems if s not in drop]
    mutations = list(edits)
    if extra is not None:
        copies.append(extra[:2])
        mutations.append(extra[1:])
    if edit is not None:
        mutations.append(edit)
    for from_stem, stem in copies:
        os.makedirs(os.path.join(rec, "sets", stem))
        shutil.copyfile(os.path.join(src, "sets", from_stem, "report.json"),
                        os.path.join(rec, "sets", stem, "report.json"))
    for stem, mutate in mutations:
        path = os.path.join(rec, "sets", stem, "report.json")
        rep = load_json(path)
        mutate(rep)
        with open(path, "w") as f:
            json.dump(rep, f)
    p = subprocess.run([sys.executable, "-I", summarize, rec]
                       + (default_args if args is None else args),
                       capture_output=True, text=True)
    out = os.path.join(rec, "record.json")
    if not os.path.isfile(out):
        return p, None
    if raw:
        with open(out, "rb") as f:
            return p, f.read()
    return p, load_json(out)
