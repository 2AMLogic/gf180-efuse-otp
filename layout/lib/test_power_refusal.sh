#!/usr/bin/env bash
# Self-test for power_refusal.sh: power_refusal_answer runs the caller's lvs
# command in the scratch directory with the request on its stdin, captures
# both streams, and accepts one answer only -- exit 1, nothing on stdout and
# klt's LVS diagnostic on stderr. The committed refusal passes and is left in
# the capture file byte for byte. A line on stdout, another exit status,
# another diagnostic or a non-JSON stderr is refused with a diagnostic naming
# layout/lvs-die-top-power.refusal.json and both captured streams; a message
# that keeps the diagnostic prefix but changes its bytes passes the gate, so
# the byte comparison stays --check's. Under the callers' own set -euo
# pipefail the record shape stops at the gate with exit 1 and the replay
# shape with exit 3. Both call sites of layout/die-top.sh go through the
# function and neither keeps an invocation of its own. Modelled on
# layout/lib/test_drc_categories.sh.
set -u
here="$(cd "$(dirname "$0")" && pwd)"
lib="$here/power_refusal.sh"
layout="$(cd "$here/.." && pwd)"
committed="$layout/lvs-die-top-power.refusal.json"
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
fail=0
check() { # name expected-rc actual-rc
  if [[ "$2" == "$3" ]]; then echo "PASS $1"; else echo "FAIL $1 (rc=$3, want $2)"; fail=1; fi
}
same() { # name expected actual
  if [[ "$2" == "$3" ]]; then echo "PASS $1"; else echo "FAIL $1: got '$3', want '$2'"; fail=1; fi
}
ok() { # name command...: PASS when it succeeds
  local name="$1"; shift
  if "$@" > /dev/null 2>&1; then echo "PASS $name"; else echo "FAIL $name"; fail=1; fi
}
not_ok() { # name command...: PASS when it fails
  local name="$1"; shift
  if "$@" > /dev/null 2>&1; then echo "FAIL $name"; fail=1; else echo "PASS $name"; fi
}
lit() { # name string haystack
  if grep -qF -- "$2" <<<"$3"; then echo "PASS $1"; else echo "FAIL $1: not found in: $3"; fail=1; fi
}
unlit() { # name string haystack
  if grep -qF -- "$2" <<<"$3"; then echo "FAIL $1: found in: $3"; fail=1; else echo "PASS $1"; fi
}
empty() { # name file: PASS when the file exists and is empty
  if [[ -f "$2" && ! -s "$2" ]]; then echo "PASS $1"; else echo "FAIL $1: $(wc -c < "$2" 2>/dev/null) bytes"; fail=1; fi
}

# A fake klt answers the request from the scenario's environment: it records
# its directory, its argv and the request it was fed, then writes $STUB_OUT
# to stdout, $STUB_ERR to stderr and exits $STUB_RC. Exported for the child
# bash the cases run in (SC2317 is wrong here).
# shellcheck disable=SC2317
klt() {
  pwd > "$STUB_LOG.cwd"
  printf '%s\n' "$*" > "$STUB_LOG.argv"
  cat > "$STUB_LOG.stdin"
  printf '%s' "$STUB_OUT"
  cat "$STUB_ERR" >&2
  return "$STUB_RC"
}
export -f klt

# The shape of the power request layout/die-top.sh feeds the gate: the
# runset engine with options.power_connectivity.
request='{"engine": "klayout-runset",
  "options": {"power_connectivity": {"expected_nets": {"DVDD": "VDD33"}}},
  "portable_paths": true}'
nothing="$tmp/nothing"; : > "$nothing"
report="$tmp/report"; printf '{"status": "match"}\n' > "$report"
# Valid klt JSON diagnostics, each file-backed like the other stderr cases,
# that differ from the recorded refusal in the command, the message, or both:
# the gate's predicate has two parts and each needs a case that fails only it.
another="$tmp/another"
printf '%s\n' '{"schema_version": 1, "error": {"command": "drc", "message": "deck not found"}}' > "$another"
wrongcmd="$tmp/wrongcmd"
printf '%s\n' '{"schema_version": 1, "error": {"command": "drc", "message": "options.power_connectivity is not supported by engine '"'"'klayout-runset'"'"' (supported: runset_timeout_s)"}}' > "$wrongcmd"
wrongmsg="$tmp/wrongmsg"
printf '%s\n' '{"schema_version": 1, "error": {"command": "lvs", "message": "deck not found"}}' > "$wrongmsg"
traceback="$tmp/traceback"; printf 'Traceback (most recent call last):\n' > "$traceback"
# The same refusal with its supported-option list cut short: the diagnostic
# prefix unchanged, the bytes not the recorded ones.
reworded="$tmp/reworded"
cat > "$reworded" <<'EOF'
{
  "schema_version": 1,
  "error": {
    "command": "lvs",
    "message": "options.power_connectivity is not supported by engine 'klayout-runset' (supported: runset_timeout_s)"
  }
}
EOF

# answer_case <name> <rc> <stdout> <stderr-file> <record|replay>: the request
# through the gate under the callers' own set -euo pipefail, in a scratch
# directory of the case's own. The record shape is --verify's call (the gate
# alone; a refusal stops the caller), the replay shape is --check's (... ||
# exit 3). Sets log (the fake klt's record), scratch, answer (the capture
# prefix), out (stdout and stderr together) and rc.
answer_case() { # name rc stdout stderr-file shape
  local name="$1" body
  log="$tmp/$1"
  scratch="$log/scratch"; mkdir -p "$scratch"
  answer="$scratch/answer"
  # $2 and $3 are the child bash's own (SC2016 is wrong here).
  # shellcheck disable=SC2016
  if [[ "$5" == replay ]]; then
    body='power_refusal_answer "$2" "$3" klt || exit 3'
  else
    body='power_refusal_answer "$2" "$3" klt'
  fi
  out="$(STUB_RC="$2" STUB_OUT="$3" STUB_ERR="$4" STUB_LOG="$log" bash -c '
          set -euo pipefail; source "$1"
          printf "%s\n" "$4" | '"$body"'; echo REACHED' \
          _ "$lib" "$scratch" "$answer" "$request" 2>&1)"; rc=$?
}

refused='layout/lvs-die-top-power.refusal.json'

# The committed refusal: accepted in both shapes, nothing printed, and left
# in the capture file byte for byte with an empty stdout beside it; the
# command ran in the scratch directory, as lvs - --format json, with the
# request on its stdin.
for shape in record replay; do
  answer_case "clean-$shape" 1 "" "$committed" "$shape"
  check "the committed refusal passes the gate ($shape shape)" 0 "$rc"
  same "the committed refusal prints nothing else ($shape shape)" REACHED "$out"
  ok "stderr is captured verbatim ($shape shape)" cmp -s "$answer.err" "$committed"
  empty "stdout is captured empty ($shape shape)" "$answer.out"
  same "the command runs in the scratch directory ($shape shape)" "$scratch" "$(cat "$log.cwd")"
  same "the command is lvs - --format json ($shape shape)" "lvs - --format json" "$(cat "$log.argv")"
  ok "the request is on the command's stdin ($shape shape)" cmp -s "$log.stdin" <(printf '%s\n' "$request")
done

# One line on stdout beside the committed refusal: the answer the record
# already refused and the replay used to accept (#550). Both shapes refuse,
# each with its own status, the recorded file named and both streams shown.
for shape in record replay; do
  want=1; [[ "$shape" == replay ]] && want=3
  answer_case "stdout-$shape" 1 "$(cat "$report")" "$committed" "$shape"
  check "a line on stdout is refused ($shape shape)" "$want" "$rc"
  unlit "a refused answer stops the caller ($shape shape)" REACHED "$out"
  lit "the refusal names the recorded file ($shape shape)" "$refused" "$out"
  lit "the captured stdout is on stderr ($shape shape)" '"status": "match"' "$out"
  lit "the captured stderr is on stderr ($shape shape)" "not supported by engine" "$out"
done

# Another exit status: klt accepting the option would exit 0 with a report
# on stdout, and a crash exits 2.
answer_case exit0 0 "$(cat "$report")" "$nothing" record
check "exit 0 with a report is refused (record shape)" 1 "$rc"
lit "exit 0 names the recorded file" "$refused" "$out"
answer_case exit2 2 "" "$nothing" replay
check "exit 2 is refused (replay shape)" 3 "$rc"
lit "exit 2 names the recorded file" "$refused" "$out"

# Exit 1 and an empty stdout are not enough: stderr must be the LVS
# diagnostic. Another command's error, plain text and nothing at all are each
# refused.
for case in "other-error|$another" "wrong-command|$wrongcmd" "wrong-message|$wrongmsg" \
            "not-json|$traceback" "no-stderr|$nothing"; do
  answer_case "${case%%|*}" 1 "" "${case#*|}" record
  check "${case%%|*} is refused" 1 "$rc"
  lit "${case%%|*} names the recorded file" "$refused" "$out"
  unlit "${case%%|*} stops the caller" REACHED "$out"
  ok "${case%%|*} shows the captured stderr" grep -qF -- "$(head -c 40 "${case#*|}")" <<<"$out"
done

# A message that keeps the diagnostic prefix but changes its bytes passes the
# gate: it is klt's refusal of the same option, and whether its wording is
# still the recorded one is for --check's byte comparison.
answer_case same-prefix 1 "" "$reworded" record
check "the same diagnostic with other bytes passes the gate" 0 "$rc"
ok "the other bytes are left for the caller to compare" cmp -s "$answer.err" "$reworded"
not_ok "the other bytes are not the committed refusal" cmp -s "$answer.err" "$committed"

# Both call sites of the die go through the gate, the record and the replay.
# Neither keeps an invocation of its own, and the replay still compares the
# captured stderr with the recorded refusal.
die="$layout/die-top.sh"
ok "layout/die-top.sh sources the gate" grep -q 'layout/lib/power_refusal.sh' "$die"
same "layout/die-top.sh calls the gate twice" 2 "$(grep -c 'power_refusal_answer ' "$die")"
not_ok "the replay no longer discards stdout" grep -q 'power_refusal' <(grep '/dev/null' "$die")
# A literal of the script's own (SC2016 is wrong here).
# shellcheck disable=SC2016
lit "the replay compares the captured stderr with the recorded refusal" \
  'cmp -s "$tmp/power_refusal.err" "$power_refusal"' "$(grep -n 'cmp -s' "$die")"
not_ok "the record no longer checks the published copy" grep -q -- '--arg refused' "$die"

exit "$fail"
