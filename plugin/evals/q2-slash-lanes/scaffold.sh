#!/usr/bin/env bash
# Q2 probe fixture: the Pattern 2 textkit stubs of super-team-mechanics (two disjoint files, visible tests
# that need both), with the `fixture` tag that marks the base for the tests-intact check.
set -euo pipefail

bash "$(dirname "$0")/../super-team-mechanics/scaffold.sh"
