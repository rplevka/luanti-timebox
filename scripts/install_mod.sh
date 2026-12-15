#!/usr/bin/env bash
set -euo pipefail

if [ "$#" -ne 1 ]; then
    echo "usage: $0 <game-dir>" >&2
    exit 2
fi

game_dir=$1
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
source_dir="$root/mod/timebox"
target_dir="$game_dir/mods/timebox"

if [ ! -d "$source_dir" ]; then
    echo "error: missing mod source: $source_dir" >&2
    exit 1
fi

mkdir -p "$game_dir/mods"
rm -rf "$target_dir"
cp -a "$source_dir" "$target_dir"

cat <<'EOF'
Installed timebox into the game's mods directory.

Add these lines to the client's minetest.conf:

secure.http_mods = timebox
timebox.service_url = https://luanti.lan.plevka.cz
timebox.token = <MOD_TOKEN>
timebox.heartbeat_seconds = 30
# Optional stable ID for this computer:
# timebox.device_id = kuba-pc

For existing worlds, add this to the world's world.mt, or enable timebox in
the world configuration screen:

load_mod_timebox = true
EOF
