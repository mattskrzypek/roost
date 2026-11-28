#!/usr/bin/env bash
# Validate an installed profile on a private KWin instance and D-Bus session.
# shellcheck disable=SC2016
set -Eeuo pipefail
repo_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
profile=${1:?Pass pc or thinkpad}
fresh=${2:?Pass the path to the extracted Fresh binary}
theme=${3:-izzet}
has_private=0
[[ -d "$repo_dir/private/manifests" ]] && has_private=1
task_home=$(mktemp -d "/tmp/roost-$profile-XXXXXX")
printf 'Isolated Plasma test home: %s\n' "$task_home"
export HOME="$task_home"
export XDG_CONFIG_HOME="$task_home/.config"
export XDG_DATA_HOME="$task_home/.local/share"
export XDG_STATE_HOME="$task_home/.local/state"
export XDG_CACHE_HOME="$task_home/.cache"
export XDG_RUNTIME_DIR="$task_home/runtime"
install -d -m 700 "$XDG_RUNTIME_DIR"
export XDG_CURRENT_DESKTOP=KDE QT_QPA_PLATFORM=wayland KWIN_COMPOSE=Q LIBGL_ALWAYS_SOFTWARE=1 WAYLAND_DISPLAY=izzet-test
python -B -c 'import sys; from pathlib import Path; sys.path.insert(0,sys.argv[1]+"/scripts"); from configure import apply, Desktop; from software import catalog,expand; from plan import resolve; from platforms import Host,qt_dbus,version; root=Path(sys.argv[1]); apps,profiles,options=catalog(root); host=Host("arch","cachyos","","cachyos"); plan=resolve(root,host,options,expand(apps,profiles[sys.argv[2]])); desktop=Desktop(host.distribution,version("kwin_wayland"),version("kitty"),qt_dbus()); apply(Path.home(),sys.argv[2],set(plan.native),Path(sys.argv[3]),desktop,{},sys.argv[4])' "$repo_dir" "$profile" "$fresh" "$theme"
timeout 50s dbus-run-session -- bash -eu -c '
    width=1920
    height=1200
    if [[ $1 == pc ]]; then width=1080; height=1920; fi
    kwin_wayland --virtual --width "$width" --height "$height" --socket izzet-test --no-lockscreen --no-kactivities >"$HOME/kwin.log" 2>&1 &
    kwin_pid=$!
    trap '\''kill "$kwin_pid" "${plasma_pid:-}" 2>/dev/null || true'\'' EXIT
    for attempt in {1..40}; do
        [[ -S "$XDG_RUNTIME_DIR/izzet-test" ]] && break
        sleep 0.2
    done
    [[ -S "$XDG_RUNTIME_DIR/izzet-test" ]]
    plasmashell >"$HOME/plasma.log" 2>&1 &
    plasma_pid=$!
    "$HOME/.local/bin/roost-first-login"
    [[ $(kreadconfig6 --file kdeglobals --group General --key ColorScheme) == "${2^}Pigeons" ]]
    [[ $(qdbus6 org.kde.KWin /Scripting org.kde.kwin.Scripting.isScriptLoaded coop-quick-tile-gaps) == true ]]
    task_desktop=$(qdbus6 org.kde.plasmashell /PlasmaShell org.kde.PlasmaShell.evaluateScript '\''const p=panels().find(x=>x.screen===0); const d=desktopForScreen(0); d.currentConfigGroup=["Wallpaper","org.kde.image","General"]; print(JSON.stringify({edge:p.location,height:p.height,floating:p.floating,widgets:p.widgets().map(x=>x.type),image:d.readConfig("Image"),desktopWidgets:d.widgets().map(x=>x.type)}));'\'')
    python -c '\''import json,pathlib,sys; state=json.loads(sys.argv[1]); ov=pathlib.Path(sys.argv[4])/ "private/overlay.json"; extra=json.loads(ov.read_text()).get("pc_panel_widgets",[]) if ov.is_file() else []; assert state["edge"]=="top" and state["height"]==28 and state["floating"],state; assert state["image"].endswith("/" + sys.argv[3] + "-pigeons/" + ("wallpaper-portrait.png" if sys.argv[2]=="pc" else "wallpaper.png")),state; assert ("org.kde.plasma.digitalclock" in state["desktopWidgets"]) == (sys.argv[2]=="pc"),state; assert "org.kde.plasma.pager" in state["widgets"],state; assert all((w in state["widgets"]) == (sys.argv[2]=="pc") for w in extra),state'\'' "$task_desktop" "$1" "$2" "$4"
    terminal_shortcut=$(gdbus call --session --dest org.kde.kglobalaccel --object-path /component/coop_terminal_desktop --method org.kde.kglobalaccel.Component.allShortcutInfos)
    [[ $terminal_shortcut == *285212676* ]]
    theme_shortcut=$(gdbus call --session --dest org.kde.kglobalaccel --object-path /component/coop_theme_desktop --method org.kde.kglobalaccel.Component.allShortcutInfos)
    [[ $theme_shortcut == *335544397* ]]
    [[ $(qdbus6 org.kde.kglobalaccel /component/coop_theme_desktop org.kde.kglobalaccel.Component.isActive) == true ]]
    if [[ $3 == 1 ]]; then
        multi_shortcut=$(gdbus call --session --dest org.kde.kglobalaccel --object-path /component/coop_browser_desktop --method org.kde.kglobalaccel.Component.allShortcutInfos)
        [[ $multi_shortcut =~ \[([0-9]+),\ ([0-9]+)\] ]]
    fi
    task_count=$(wc -l < "$HOME/.local/state/roost/first-login.log")
    "$HOME/.local/bin/roost-first-login"
    [[ $(wc -l < "$HOME/.local/state/roost/first-login.log") -eq $task_count ]]
    "$HOME/.local/bin/roost-theme" grixis --assets-root "$4/assets"
    [[ $(kreadconfig6 --file kdeglobals --group General --key ColorScheme) == "GrixisPigeons" ]]
    if command -v rofi >/dev/null; then
        rofi -config "$HOME/.config/coop-workstation/launcher.rasi" -dump-theme >/dev/null
    fi
    switched_image=$(qdbus6 org.kde.plasmashell /PlasmaShell org.kde.PlasmaShell.evaluateScript '\''const d=desktopForScreen(0); d.currentConfigGroup=["Wallpaper","org.kde.image","General"]; print(d.readConfig("Image"));'\'')
    expected_crop=wallpaper.png
    [[ $1 == pc ]] && expected_crop=wallpaper-portrait.png
    [[ $switched_image == *"/grixis-pigeons/$expected_crop" ]]
    "$HOME/.local/bin/roost-first-login"
    [[ $(wc -l < "$HOME/.local/state/roost/first-login.log") -eq $task_count ]]
' test "$profile" "$theme" "$has_private" "$repo_dir"
printf 'PASS: %s real isolated Plasma first login and repeat run. Logs: %s\n' "$profile" "$task_home"
