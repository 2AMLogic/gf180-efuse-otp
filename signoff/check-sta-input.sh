#!/usr/bin/env bash
# STA-input binding check for T1 item 5 (digital): the cited `klt sta` report
# must still describe the committed routed DEF, read through the grader's own
# input verdict rather than the row status.
#   - layout/efuse_otp_ctrl.def is staged byte for byte at the path each report
#     cited for 5.digital records for it (def_path, scope repo). A report may
#     record the committed DEF itself (klt 0.10.10 does, and nothing is then
#     staged) or the gitignored P&R scratch, layout/.klt/place-and-route/,
#     which a fresh checkout never has.
#   - the pinned klt re-grades signoff/block-manifest.json into scratch; the
#     committed record is never rewritten
#   - every kind: sta citation of item 5 digital reads input_verified true.
#     The row status is not enough: it reads met for a substituted DEF too.
#   signoff/check-sta-input.sh                     exit 0 = bound, 1 = not bound
#   signoff/check-sta-input.sh --negative-control  stage a deliberately different
#     DEF and require input_verified false: proves the verdict, not the row
#     status, is what separates the cited route from another one
# Exit 2 when the pinned klt cannot be reached (signoff/klt.sh), or the DEF, a
# cited report or its recorded path is missing or unusable: unavailable is a
# failure, never a skip. A file already at a recorded path (what a local
# layout/pnr.sh run leaves) is moved aside and restored byte for byte; a staged
# copy is removed with the directories created for it. The harness job in CI
# runs only --negative-control: its re-grade step reads the positive verdict
# off the re-grade it already produced, through scripts/ci/check_sta_input.py
# (the reader this script shares). The plain mode is for a local run or a
# report that cites a scratch path. It needs uv and the pinned klt, so not
# scripts/ci/check_ci.sh. Self-test: scripts/ci/test_check_sta_input.py
set -euo pipefail
cd "$(dirname "$0")/.."
# shellcheck source=klt.sh
. signoff/klt.sh

mode=check
case "${1:-}" in
  "") ;;
  --negative-control) mode=negative-control ;;
  *) echo "Usage: $0 [--negative-control]" >&2; exit 2 ;;
esac
if [ "$#" -gt 1 ]; then echo "Usage: $0 [--negative-control]" >&2; exit 2; fi

def=layout/efuse_otp_ctrl.def
manifest=signoff/block-manifest.json
[ -f "$def" ] || { echo "FAIL: committed routed DEF missing: $def" >&2; exit 2; }

work=$(mktemp -d)
staged=() backups=() created_dirs=()
cleanup() {
  local i restore_failed=0
  for ((i = 0; i < ${#staged[@]}; i++)); do
    rm -f -- "${staged[$i]}" || true
    if [ -n "${backups[$i]}" ]; then
      mv -f -- "${backups[$i]}" "${staged[$i]}" || { echo "FAIL: could not restore ${staged[$i]}" >&2; restore_failed=1; }
    fi
  done
  # created_dirs is collected leaf first, so this order empties a directory
  # before its parent; one the grader wrote into is left in place.
  for ((i = 0; i < ${#created_dirs[@]}; i++)); do
    rmdir -- "${created_dirs[$i]}" 2>/dev/null || true
  done
  rm -rf -- "$work"
  [ "$restore_failed" = 0 ] || exit 2
}
trap cleanup EXIT

# The repo-relative DEF path each cited report records, one per line. Only a
# repo scope can be staged; anything else (absolute, escaping, foreign scope)
# is refused rather than resolved.
python3 -I - "$manifest" "$work/recorded" <<'PY'
import json, sys
from pathlib import Path, PurePosixPath


def fail(message):
    print("FAIL:", message, file=sys.stderr)
    sys.exit(2)


manifest, out = sys.argv[1:]
try:
    with open(manifest, encoding="utf-8") as stream:
        entries = json.load(stream)["evidence"]["5.digital"]
except (OSError, ValueError, KeyError, TypeError) as e:
    fail("cannot read the 5.digital evidence list in %s: %s" % (manifest, e))
if not isinstance(entries, list):
    fail("5.digital evidence in %s is not a list" % manifest)
recorded = []
for entry in entries:
    cited = entry.get("file") if isinstance(entry, dict) else None
    try:
        with open(cited, encoding="utf-8") as stream:
            report = json.load(stream)
    except (OSError, ValueError, TypeError) as e:
        fail("cannot read the report cited for 5.digital, %s: %s" % (cited, e))
    if not isinstance(report, dict):
        fail("%s, cited for 5.digital, is not a JSON object" % cited)
    def_path = report.get("def_path")
    if def_path is None:
        continue
    if not isinstance(def_path, dict):
        fail("%s records a def_path that is not an object" % cited)
    path, scope = def_path.get("path"), def_path.get("scope")
    rel = PurePosixPath(path if isinstance(path, str) else "")
    if scope != "repo" or not path or rel.is_absolute() or ".." in rel.parts:
        fail("%s records its DEF as %r (scope %r); expected a repo-relative def_path"
             % (cited, path, scope))
    if path not in recorded:
        recorded.append(path)
if not recorded:
    fail("no report cited for 5.digital records a def_path")
Path(out).write_text("\n".join(recorded) + "\n", encoding="utf-8")
PY
mapfile -t recorded < "$work/recorded"

# The negative control moves the start of the first routed segment by one
# micron (2000 database units at the DEF's own UNITS): still a DEF, no longer
# the bytes the report cites.
staged_def="$def"
if [ "$mode" = negative-control ]; then
  python3 -I - "$def" "$work/negative.def" <<'PY'
import re, sys

src, dst = sys.argv[1:]
with open(src, encoding="utf-8", errors="surrogateescape", newline="") as stream:
    text = stream.read()
m = re.search(r"\+ ROUTED[^\n]*?\(\s*(\d+)(\s+)(\d+)\s*\)", text)
if not m:
    print("FAIL: negative control found no routed segment to move in " + src, file=sys.stderr)
    sys.exit(2)
moved = text[:m.start(1)] + str(int(m.group(1)) + 2000) + m.group(2) + m.group(3) + text[m.end(3):]
assert moved != text, "negative control edit changed nothing"
with open(dst, "w", encoding="utf-8", errors="surrogateescape", newline="") as stream:
    stream.write(moved)
PY
  staged_def="$work/negative.def"
fi

for path in "${recorded[@]}"; do
  # A recorded path that is the committed DEF itself needs no copy in the
  # check; the negative control's different DEF still replaces it below.
  if [ "$staged_def" = "$path" ]; then continue; fi
  backup=""
  if [ -e "$path" ] || [ -L "$path" ]; then
    if [ ! -f "$path" ] || [ -L "$path" ]; then
      echo "FAIL: $path exists and is not a regular file; refusing to replace it" >&2
      exit 2
    fi
    backup="$work/backup-${#staged[@]}"
    mv -- "$path" "$backup"
  fi
  staged+=("$path")
  backups+=("$backup")
  d="$(dirname "$path")"
  while [ ! -d "$d" ]; do created_dirs+=("$d"); d="$(dirname "$d")"; done
  mkdir -p -- "$(dirname "$path")"
  cp -- "$staged_def" "$path"
done
echo "staged $staged_def at: ${recorded[*]}"

# 0 = all met, 3 = report produced with items unmet (the expected state of
# this block); anything else means the grader itself did not run.
rc=0
klt signoff --manifest "$manifest" --format json > "$work/regraded.json" || rc=$?
if [ "$rc" != 0 ] && [ "$rc" != 3 ]; then
  cat "$work/regraded.json" >&2
  echo "FAIL: klt signoff exited $rc" >&2
  exit 2
fi

# Every kind: sta citation of item 5 digital reads input_verified true, or
# false for the negative control's moved DEF.
if [ "$mode" = check ]; then
  python3 -I scripts/ci/check_sta_input.py "$work/regraded.json" --committed "$def" --staged "${recorded[@]}"
else
  python3 -I scripts/ci/check_sta_input.py "$work/regraded.json" --negative-control \
    --committed "$def" --staged "${recorded[@]}"
fi
