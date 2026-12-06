#!/usr/bin/env bash
# Self-test for drc_categories.sh: discover_rule_categories writes the
# expected-category file from the empty-layout listing, the 27 EF.* IDs and
# the positive counts of a --max-violations 0 probe, each through the
# caller's own drc command and its deck arguments. A probe exiting 0, 3 or 4
# (coverage_unknown) writes byte-identical files; a positive count is in, a
# zero count is out; exit 4 with a clean status fails; any other exit
# propagates with the probe on stderr and no file written. The 27 IDs are the
# ones the committed native reports checked, and both callers go through the
# function with no private probe of their own. Modelled on signoff/test-klt.sh.
set -u
here="$(cd "$(dirname "$0")" && pwd)"
lib="$here/drc_categories.sh"
layout="$(cd "$here/.." && pwd)"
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

# A fake klt, and a fake die_klt as its symlink, answer the listing and the
# probe from the scenario's environment and log every invocation.
fb="$tmp/fakebin"; mkdir -p "$fb"
cat > "$fb/klt" <<'KLT'
#!/usr/bin/env bash
echo "$(basename "$0") $*" >> "$STUB_LOG"
case " $* " in
  *" --list-rule-categories ") printf '%s\n' "$STUB_LISTED";;
  *" --max-violations 0 "*) printf '%s\n' "$STUB_PROBE"; exit "$STUB_RC";;
  *) echo "fake klt: unexpected argv: $*" >&2; exit 99;;
esac
KLT
chmod +x "$fb/klt"; ln -s klt "$fb/die_klt"
export PATH="$fb:$PATH" STUB_LOG="$tmp/klt.log" STUB_LISTED=$'M1.1\nM2.1\nM1.4'
: > "$STUB_LOG"

# probe_case <name> <probe-rc> <probe-json> <drc command...>: discover into
# <name>/expected under the callers' own set -euo pipefail, from a scratch
# cwd. Sets expected (the file), out (its output, stderr included) and rc.
probe_case() { # name probe-rc probe-json cmd...
  local name="$1"; shift
  expected="$tmp/$name/expected"; mkdir -p "$tmp/$name"
  out="$(cd "$tmp/$name" && STUB_RC="$1" STUB_PROBE="$2" bash -c '
          set -euo pipefail; source "$1"
          discover_rule_categories "$2" efuse_otp_array x.gds "${@:3}"; echo REACHED' \
          _ "$lib" "$expected" "${@:3}" 2>&1)"; rc=$?
}
counts='{"DCF.1b":2,"M1.4":1,"PL.8":0}'

# The 27 foundry IDs spelled out, not the brace list the function uses. The
# expected set: the listing, the IDs and the positive counts, sorted. PL.8
# is counted at zero and not listed, so it is out; M1.4 is listed and
# counted, so it is in once.
ef27=(EF.01 EF.02 EF.03 EF.04a EF.04b EF.04c EF.04d
      EF.05 EF.06 EF.07 EF.08 EF.09 EF.10 EF.11 EF.12 EF.13 EF.14 EF.15
      EF.16a EF.16b EF.17 EF.18 EF.19 EF.20 EF.21 EF.22a EF.22b)
oracle="$tmp/oracle"; printf '%s\n' "${ef27[@]}" M1.1 M2.1 M1.4 DCF.1b | LC_ALL=C sort -u > "$oracle"

# A probe that exits 0, 3 (findings) or 4 (coverage_unknown): the expected
# set, and the caller goes on.
for spec in '0 clean' '3 violations' '4 coverage_unknown'; do
  read -r prc status <<< "$spec"
  probe_case "exit$prc" "$prc" "{\"status\":\"$status\",\"rule_counts\":$counts}" klt drc --deck gf180mcu
  check "probe exit $prc goes on" 0 "$rc"
  same "probe exit $prc prints nothing else" REACHED "$out"
  ok "probe exit $prc writes the expected set" cmp -s "$oracle" "$expected"
done
for other in exit3 exit4; do
  ok "exits 0, 3 and 4 write byte-identical files ($other)" cmp -s "$tmp/exit0/expected" "$tmp/$other/expected"
done
ok "a positive-count category appears" grep -qxF DCF.1b "$tmp/exit0/expected"
not_ok "a zero-count category is omitted" grep -qxF PL.8 "$tmp/exit0/expected"
same "a category both listed and counted appears once" 1 "$(grep -cxF M1.4 "$tmp/exit0/expected")"
log="$(cat "$STUB_LOG")"
lit "listing runs through the caller's command" \
  "klt drc --deck gf180mcu --list-rule-categories" "$log"
lit "probe runs through the caller's command" \
  "klt drc --deck gf180mcu --top efuse_otp_array x.gds --max-violations 0 --format json" "$log"
same "nothing but the listing and the probe ran" 6 "$(wc -l <<< "$log")"
not_ok "every invocation is the caller's command" grep -v '^klt ' <<< "$log"

# The second caller's shape: a two-word command with more deck arguments.
: > "$STUB_LOG"
probe_case die_klt 0 "{\"status\":\"clean\",\"rule_counts\":$counts}" die_klt drc --deck gf180mcu --deck-var decks=all
check "a two-word drc command exits 0" 0 "$rc"
ok "a two-word drc command writes the expected set" cmp -s "$oracle" "$expected"
lit "two-word command argv" \
  "die_klt drc --deck gf180mcu --deck-var decks=all --top efuse_otp_array x.gds --max-violations 0 --format json" "$(cat "$STUB_LOG")"

# Exit 4 with a clean status is refused: jq's 1, no file, the caller stops.
probe_case exit4clean 4 '{"status":"clean","rule_counts":{}}' klt drc --deck gf180mcu
check "probe exit 4 with a clean status fails" 1 "$rc"
not_ok "a clean exit 4 stops the caller" grep -qF REACHED <<< "$out"
not_ok "a clean exit 4 writes no file" test -e "$expected"

# Any other exit is the probe's, with its report on stderr and no file.
probe_case exit7 7 '{"status":"error","error":"deck failed"}' klt drc --deck gf180mcu
check "any other probe exit propagates" 7 "$rc"
ok "a failed probe's report is on stderr" grep -qF '"deck failed"' <<< "$out"
not_ok "a failed probe stops the caller" grep -qF REACHED <<< "$out"
not_ok "a failed probe writes no file" test -e "$expected"

# The function's own return codes, with no set -e behind them: a clean exit
# 4 is jq's 1, any other exit is the probe's.
# shellcheck source=drc_categories.sh
source "$lib"
mkdir -p "$tmp/direct"
export STUB_RC=4 STUB_PROBE='{"status":"clean","rule_counts":{}}'; rc=0
discover_rule_categories "$tmp/direct/expected" efuse_otp_array x.gds klt drc --deck gf180mcu || rc=$?
check "a clean exit 4 returns jq's 1" 1 "$rc"
export STUB_RC=7 STUB_PROBE='{"status":"error"}'; rc=0
discover_rule_categories "$tmp/direct/expected" efuse_otp_array x.gds klt drc --deck gf180mcu 2> /dev/null || rc=$?
check "any other probe exit is returned" 7 "$rc"
not_ok "either failure leaves no file" test -e "$tmp/direct/expected"

# The IDs are the 27 EF.* rules each committed native report checked.
for report in "$layout/variant-2x2/drc-array.native.report.json" "$layout/drc-die-top-array.native.report.json"; do
  ef="$(jq -r '.coverage.rules_checked[] | select(startswith("EF."))' "$report")"
  same "${report#"$layout"/} checked exactly these 27 EF.* rules" \
    "$(printf '%s\n' "${ef27[@]}" | LC_ALL=C sort)" "$(sort <<< "$ef")"
done

# Both callers go through the function, and neither keeps a private probe.
for caller in "$layout/drc.sh" "$layout/die-top.sh"; do
  ok "${caller#"$layout"/} calls discover_rule_categories" grep -q 'discover_rule_categories ' "$caller"
  not_ok "${caller#"$layout"/} keeps no probe of its own" grep -q -- '--max-violations' "$caller"
done

exit "$fail"
