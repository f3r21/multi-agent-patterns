#!/usr/bin/env bash
# scripts/eval.sh: the only way Claude Code may run `claude plugin eval` in this repo
# (.claude/settings.json denies the direct call and allows this script; Claude cannot edit it).
#
# Enforces, before the run:
#   - an explicit --max-cost-usd, at most CAP_MAX (ADR-0009: USD 5 per pattern; Fernando raises it here);
#   - pinned --model and --judge-model, so scores stay comparable across harness updates;
#   - a branch budget in .eval-budget (gitignored; first line = USD left; Fernando writes it),
#     with room for the cap plus one cap of overshoot, because --max-cost-usd is checked only
#     before each run starts and runs already started finish past it.
#   - a committed repo: no uncommitted or untracked files anywhere (ignored files aside), and the eval
#     target (first argument) resolving inside plugin/evals/. This script runs outside Claude Code's
#     sandbox (sandbox.excludedCommands), and the eval executes scaffolds and hooks as the user;
#     ADR-0008's spike showed an excluded command can reopen every path. Whatever runs unsandboxed is
#     in a commit first, under plugin/evals/.
# After the run: subtracts costUsd from the new aggregate-result.json (the whole cap if it cannot
# find it), and logs the run to .eval-budget.log.
#
# USD figures are the harness's list-price estimate; with the Keychain key they draw on the Console org's credits. This is a guardrail on the
# normal path, not a sandbox.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"

CAP_MAX=5
LEDGER=.eval-budget
RESULTS=plugin/evals/results

die() { echo "eval.sh: $*" >&2; exit 2; }
num() { python3 -I -c 'import sys; float(sys.argv[1])' "$1" 2>/dev/null; }

cap="" model="" judge=""
args=("$@")
for ((i = 0; i < ${#args[@]}; i++)); do
  case ${args[i]} in
    --max-cost-usd) cap=${args[i+1]:-} ;;
    --model) model=${args[i+1]:-} ;;
    --judge-model) judge=${args[i+1]:-} ;;
    --publish-report) die "--publish-report is not allowed; reports stay local" ;;
  esac
done

[[ -n $cap ]] || die "--max-cost-usd is required"
num "$cap" || die "--max-cost-usd must be a number"
python3 -I -c 'import sys; c=float(sys.argv[1]); sys.exit(not 0 < c <= float(sys.argv[2]))' "$cap" "$CAP_MAX" \
  || die "--max-cost-usd must be in (0, $CAP_MAX]; Fernando raises CAP_MAX in this file"
[[ -n $model ]] || die "--model is required (pin it so scores are comparable)"
[[ -n $judge ]] || die "--judge-model is required (pin it so scores are comparable)"

[[ -f $LEDGER ]] || die "no budget for this branch. Fernando sets one: echo 10 > $LEDGER"
left=$(head -1 "$LEDGER")
num "$left" || die "$LEDGER first line is not a number"
python3 -I -c 'import sys; sys.exit(not float(sys.argv[2]) >= 2 * float(sys.argv[1]))' "$cap" "$left" \
  || die "budget left (USD $left) must cover the cap twice (USD $cap + overshoot margin)"

target=${1:-}
[[ -n $target && $target != -* ]] || die "the first argument must be the eval target under plugin/evals/"
python3 -I -c '
import os, sys
root = os.path.realpath("plugin/evals")
t = os.path.realpath(sys.argv[1])
sys.exit(not (os.path.isdir(t) and (t == root or t.startswith(root + os.sep))))
' "$target" || die "eval target must be a directory inside plugin/evals/ (got: $target)"

dirty=$(git status --porcelain --untracked-files=all)
[[ -z $dirty ]] || die "the repo has uncommitted changes; evals run only on committed code:
$dirty"

[[ " $* " == *" --no-publish "* ]] || set -- "$@" --no-publish

# Evals bill the Console org's API credits, not the Max plan: the key is read from the macOS Keychain
# only for this call and never printed.
key=$(security find-generic-password -s mapat-evals -w 2>/dev/null) \
  || die "no API key in the Keychain (service mapat-evals). Fernando adds it: security add-generic-password -a \"\$USER\" -s mapat-evals -w"

marker=.eval-budget.marker
: > "$marker"
set +e
ANTHROPIC_API_KEY=$key claude plugin eval "$@"
status=$?
unset key
set -e

agg=$(find "$RESULTS" -name aggregate-result.json -newer "$marker" 2>/dev/null | sort | tail -1)
rm -f "$marker"
if [[ -n $agg ]]; then
  read -r spent partial version < <(python3 -I -c '
import json, sys
d = json.load(open(sys.argv[1]))
print(d.get("costUsd") or 0, d.get("partialReason") or ("partial" if d.get("partial") else "-"), d.get("claudeVersion") or "?")
' "$agg")
else
  echo "eval.sh: no new aggregate-result.json found; charging the whole cap" >&2
  spent=$cap partial=unknown version=?
fi

python3 -I -c 'import sys; print("{:.2f}".format(float(sys.argv[1]) - float(sys.argv[2])))' "$left" "$spent" > "$LEDGER.tmp"
mv "$LEDGER.tmp" "$LEDGER"
printf '%s\t%s\tclaude %s\tUSD %.2f\tpartial=%s\texit=%s\t%s\n' \
  "$(date -u +%FT%TZ)" "$(git rev-parse --short HEAD)" "$version" "$spent" "$partial" "$status" "$*" >> "$LEDGER.log"
echo "eval.sh: spent USD $(printf '%.2f' "$spent"), budget left USD $(head -1 "$LEDGER")" >&2
exit "$status"
