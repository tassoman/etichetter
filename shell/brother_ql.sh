#!/usr/bin/env bash
set -e
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Load .env variables into environment
set -a
source "$DIR/.env"
set +a

# Run brother_ql from the local venv
exec "$DIR/bin/brother_ql" "$@"

