#!/bin/sh
# Installs (or reinstalls) the engine's LaunchAgent, so it starts at login and restarts if it
# stops. Safe to rerun after editing the plist. The plist says __HOME__ where your home folder
# goes (plists can't use ~); this fills it in.
set -eu
cd "$(dirname "$0")/.."
mkdir -p ~/.subroutiner ~/Library/LaunchAgents
chmod 700 ~/.subroutiner
# The live pipelines live outside the repo. Start from the example only if there are none yet.
[ -e ~/.subroutiner/pipelines.json ] || cp pipelines.example.json ~/.subroutiner/pipelines.json
label=com.hanmo.subroutiner
target=~/Library/LaunchAgents/"$label.plist"
sed "s|__HOME__|$HOME|g" "launchd/$label.plist" > "$target"
plutil -lint "$target" >/dev/null
launchctl bootout "gui/$(id -u)/$label" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$target"
echo "loaded $label: http://127.0.0.1:8796/health"
