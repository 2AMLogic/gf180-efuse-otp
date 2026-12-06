#!/usr/bin/env bash
# Native DRC rule-category discovery, the one definition shared by
# layout/drc.sh (the standalone array and controller) and layout/die-top.sh
# (the array as placed in the die). The placed array keeps the deck and
# options of its standalone baseline, so a change to how the expected set is
# found is made here, once. Source it: it defines one function and nothing else.
#
#   discover_rule_categories <expected-file> <top> <gds> <drc command...>
#
# Writes <expected-file>, the rule set a native `klt drc` takes as
# --expect-rule-categories-file. klt requires an exact set to count
# zero-marker rules as checked, and the deck does not declare every category
# up front. Three sources, merged and sorted:
#   -- `--list-rule-categories` on the empty layout, which is independent of
#      the stream;
#   -- the 27 foundry EF.* IDs, so the set requires them whatever the listing
#      declares (the pinned deck's listing names all 27 as well; the list
#      keeps that on the set, not on the deck revision);
#   -- every category with a positive count in a `--max-violations 0` probe
#      of <top> in <gds>. Some PDK categories (density and DBU) are emitted
#      only on a finding; a positive rule count establishes execution for
#      those, even after the geometry changes.
# <drc command...> is the caller's `klt drc` or `die_klt drc` followed by its
# deck arguments. The listing and the probe run through it unchanged, so the
# set is discovered by the producer that will check it. The report run that
# consumes <expected-file>, and its verdict, stay with the caller.
#
# The probe may exit 0, or 3 with findings. Exit 4 is accepted only with
# status coverage_unknown; any other status on 4 returns jq's 1. Any other
# exit returns the probe's own code with its report on stderr. Neither
# failure writes <expected-file>. The listing and the probe are kept in two
# scratch files beside <expected-file>, where the caller's cleanup reaches
# them. Self-test: layout/lib/test_drc_categories.sh.

discover_rule_categories() { # <expected-file> <top> <gds> <drc command...>
  local expected="$1" top="$2" gds="$3" rc=0
  shift 3
  local categories="$expected.categories" probe="$expected.probe.json"
  "$@" --list-rule-categories > "$categories"
  printf '%s\n' EF.{01..03} EF.04{a..d} EF.{05..15} EF.16{a,b} EF.{17..21} EF.22{a,b} >> "$categories"
  "$@" --top "$top" "$gds" --max-violations 0 --format json > "$probe" || rc=$?
  case "$rc" in
    0|3) ;;
    4) jq -e '.status == "coverage_unknown"' "$probe" > /dev/null || return $? ;;
    *) cat "$probe" >&2; return "$rc" ;;
  esac
  jq -r '.rule_counts | to_entries[] | select(.value > 0) | .key' "$probe" >> "$categories"
  LC_ALL=C sort -u "$categories" > "$expected"
}
