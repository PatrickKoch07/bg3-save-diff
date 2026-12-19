#!/usr/bin/env bash
# One-click launcher for Linux and Steam Deck (start.command runs this on macOS).
# The first time, it downloads uv (which brings its own Python) into the .tools folder next to
# this file. Nothing is installed anywhere else, so deleting this folder removes everything.
# If uv is already installed, that copy is used instead.
set -u
UV_VERSION=0.13.15

cd "$(dirname "$0")" || exit 1
trap 'echo; read -r -p "Press Enter to close..." _ || true' EXIT  # keep a double-clicked window open

if [ ! -f main.py ]; then
    echo "This launcher needs the rest of the project next to it."
    echo "If you opened it from inside the downloaded .zip file, extract the zip first,"
    echo "then run the launcher from the extracted folder."
    exit 1
fi

if command -v uv >/dev/null 2>&1; then
    UV=uv
else
    TOOLS="$PWD/.tools"
    export UV_INSTALL_DIR="$TOOLS/uv" UV_NO_MODIFY_PATH=1 UV_PYTHON_INSTALL_DIR="$TOOLS/python" \
        UV_CACHE_DIR="$TOOLS/cache" UV_PROJECT_ENVIRONMENT="$TOOLS/venv"
    UV="$UV_INSTALL_DIR/uv"
    if [ ! -x "$UV" ]; then
        echo "Setting things up. This only happens the first time and takes a minute or so..."
        echo
        url="https://astral.sh/uv/$UV_VERSION/install.sh"
        if command -v curl >/dev/null 2>&1; then
            curl -LsSf "$url" | sh
        elif command -v wget >/dev/null 2>&1; then
            wget -qO- "$url" | sh
        fi
        if [ ! -x "$UV" ]; then
            echo
            echo "Setup failed: couldn't download uv. Check your internet connection and try again."
            exit 1
        fi
    fi
fi

"$UV" run main.py "$@"
