#!/bin/sh
# Runs the test files side by side.
cd "$(dirname "$0")"
.venv/Scripts/python manage.py test tests --parallel 4 -v 1 "$@"
