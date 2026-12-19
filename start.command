#!/usr/bin/env bash
# One-click launcher for macOS: double-click this file in Finder (the first time, right-click it
# and choose Open). It runs start.sh, which does the setup and starts the menu.
exec bash "$(dirname "$0")/start.sh" "$@"
