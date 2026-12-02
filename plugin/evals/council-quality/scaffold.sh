#!/usr/bin/env bash
# Same fixture as council-mechanics (ADR-0009: a scaffold may run another case's scaffold).
set -euo pipefail
bash "$(dirname "$0")/../council-mechanics/scaffold.sh"
