#!/usr/bin/env bash
# Wrapper to run the package CLI from the repository root.
# Usage: scripts/run_pipeline.sh -k "关键词" [-p PAGES] [-o OUTPUT] [--no-download]

set -euo pipefail
cd "$(dirname "$0")/.."
python -m audio_data.pipeline "$@"
