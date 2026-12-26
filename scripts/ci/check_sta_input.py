#!/usr/bin/env python3
"""Require the expected input verdict on every sta citation of T1 item 5 (digital).

Reads a `klt signoff --manifest ... --format json` report and, on its one
item 5 digital row, requires at least one `kind: sta` citation and the JSON
boolean `input_verified` -- `true`, or `false` under `--negative-control` --
on every one of them (the row's `citation` and each entry of `citations`:
one file may be cited more than once, through different JSON pointers, so
none is skipped by name). `true` only says a report matches its own declared
input, so without `--negative-control` each citation's `content_hash` must
also be the sha256 of the committed routed DEF. The row status is not consulted: it reads `met` for a
substituted DEF too. The harness job's "Re-grade signoff record" step runs
this on the re-grade it just produced; signoff/check-sta-input.sh runs it on
its own re-grade with the DEF staged. The remaining options only name paths
in the messages.

Exit 0 = every sta citation reads as required, 1 = one reads otherwise, the
committed DEF cannot be read, or there is no sta citation or not exactly one
item 5 digital row.
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
COMMITTED = "layout/efuse_otp_ctrl.def"


def sta_citations(row):
    others = row.get("citations")
    return [c for c in [row.get("citation")] + (others if isinstance(others, list) else [])
            if isinstance(c, dict) and c.get("kind") == "sta"]


def fail(message):
    for line in message.splitlines():
        print("FAIL:", line, file=sys.stderr)
    return 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("report", help="a klt signoff --format json report")
    ap.add_argument("--negative-control", action="store_true",
                    help="require input_verified false on every sta citation instead of true")
    ap.add_argument("--committed", default=COMMITTED,
                    help="the committed routed DEF each verified input must be (repo-relative)")
    ap.add_argument("--staged", nargs="*", default=[],
                    help="the path(s) the DEF was staged at, named in the messages")
    args = ap.parse_args(argv)
    try:
        with open(args.report, encoding="utf-8") as stream:
            graded = json.load(stream)
    except (OSError, ValueError) as e:
        return fail("klt signoff produced no JSON report: %s" % e)
    items = graded.get("items") if isinstance(graded, dict) else None
    if not isinstance(items, list):
        return fail("klt signoff produced no item rows")
    rows = [i for i in items if isinstance(i, dict) and str(i.get("id")) == "5"
            and i.get("partition") == "digital"]
    if len(rows) != 1:
        return fail("expected one item 5 digital row in the re-grade, found %d" % len(rows))
    citations = sta_citations(rows[0])
    if not citations:
        return fail("the re-grade lists no kind: sta citation for item 5 digital")
    expected = not args.negative_control
    digest = None
    if expected:
        try:
            digest = "sha256:" + hashlib.sha256((ROOT / args.committed).read_bytes()).hexdigest()
        except OSError as e:
            return fail("cannot read the committed routed DEF: %s" % e)
    where = ", ".join(args.staged)
    at = where or "the path the report declares"
    if where:
        absent = "the grader was not shown the DEF at " + where
        differs = "the DEF at %s is not the report's declared input" % where
        unchanged = "the staged DEF at %s still hashes to the report's declared input" % where
    else:
        absent = "the DEF the report declares is absent, so the grader could not verify it"
        differs = "the DEF the report declares is not its declared input"
        unchanged = "the DEF the report declares still hashes to its declared input"
    bad = []
    for citation in citations:
        got = citation.get("input_verified")
        if expected and citation.get("content_hash") != digest:
            bad.append("%s: content_hash %s is not the committed %s (%s)"
                       % (citation.get("file"), json.dumps(citation.get("content_hash")), args.committed, digest))
        if got is expected:
            continue
        if got is None:
            bad.append("%s: input_verified null (%s)" % (citation.get("file"), absent))
        elif got is True:
            bad.append("negative control: %s still input_verified true (%s)" % (citation.get("file"), unchanged))
        elif got is False:
            bad.append("%s: input_verified false (%s)" % (citation.get("file"), differs))
        else:
            bad.append("%s: input_verified %s (expected the JSON boolean %s)"
                       % (citation.get("file"), json.dumps(got), json.dumps(expected)))
    if bad:
        # the row's `citation` repeats an entry of `citations`: report it once
        return fail("\n".join(dict.fromkeys(bad)))
    files = ", ".join(dict.fromkeys(str(citation.get("file")) for citation in citations))
    if expected:
        print("OK: item 5 digital sta citations bound to %s (input_verified true: %s)"
              % (args.committed, files))
    else:
        print("OK: negative control: a different DEF at %s reads input_verified false (%s)"
              % (at, files))
    return 0


if __name__ == "__main__":
    sys.exit(main())
