#!/bin/bash
set -e
# Resolve to this script's own directory so it works from any clone location.
cd "$(dirname "$(readlink -f "$0")")"
source venv/bin/activate
# Load environment variables from .env file
if [ -f .env ]; then
    export $(grep -v "^#" .env | grep -v "^DB_" | xargs)
fi

# Single worker keeps memory low on a 4GB Raspberry Pi (background monitoring
# tasks in app.main assume one process; do not raise without revisiting them).
exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1
