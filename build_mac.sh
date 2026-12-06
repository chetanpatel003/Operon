#!/usr/bin/env bash
# Builds Oculiz for macOS: Oculiz.app and a .dmg (SKIP_DMG=1: the .app only).
# One build path (F53): this only runs Oculiz_MacOS/build_mac.sh, the script
# CI and releases use, and exits with its status.
set -euo pipefail
exec bash "$(cd "$(dirname "$0")" && pwd)/Oculiz_MacOS/build_mac.sh" "$@"
