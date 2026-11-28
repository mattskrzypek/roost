# Roost

A reproducible KDE Plasma workstation installer with 20 illustrated pigeon themes, paired landscape and portrait wallpapers, coordinated palettes for Plasma, Kitty, Rofi, Fish, Zsh, Starship, and Fresh, an instant live theme switcher, and both graphical and terminal installers.

![Animated walkthrough of the Roost graphical installer showing distro detection, device profiles, the 20-theme gallery, live application filtering, and resolved package plan review](assets/roost-installer.gif)

## How it works

Modifying KDE Plasma's panel layout, global shortcuts, and KWin scripts while `plasmashell` is running risks race conditions when Plasma flushes its in-memory state back to `~/.config` on logout. Roost avoids terminal setup and live-session config races by splitting package installation from desktop configuration:

```mermaid
flowchart LR
    A["1. Bootstrap\n(gui_launcher.py)"] --> B["2. Plan & Install\n(gui.py + privileged.py)"]
    B --> C["3. Stage Runtime\n(~/.local/state/roost/pending)"]
    C --> D["4. Next-Login Apply\n(startplasma env hook)"]
    D --> E["5. Panel & Report\n(autostart + rollback backup)"]
```

1. **Zero-dependency bootstrap (`scripts/gui_launcher.py`)** — Double-clicking **`Roost Installer`** runs with Python's standard library alone. On a fresh KDE install without PySide6, it requests administrator rights once (`pkexec`, or `sudo` with a graphical askpass helper) to install the distro's Qt for Python package before launching the wizard.
2. **Cross-distro plan resolution (`scripts/plan.py`, `manifests/`)** — You choose a device profile (`pc` or `thinkpad`), one of 20 themes, and optional extras. Stable application IDs map to native packages (`pacman -Syu --needed`, `apt-get update && apt-get install`, or `dnf5 install`), user-scoped Flathub apps, and SHA-256-verified HTTPS releases (`fresh`, `JetBrainsMono Nerd Font`, `starship`).
3. **Self-contained staging (`scripts/gui_install.py`, `scripts/pending.py`)** — One password prompt installs native packages and sets Fish as the login shell; Flatpaks install in user scope without root. Roost then atomically stages a self-contained copy of the runtime scripts, verified downloads, and selected theme under `~/.local/state/roost/pending/` and writes a silent one-shot hook at `~/.config/plasma-workspace/env/roost-apply.sh`—so moving or deleting the repo folder afterwards never breaks setup.
4. **Pre-session apply & reversible backups (`scripts/configure.py`, `scripts/restore.py`)** — On the next login, `startplasma` sources `roost-apply.sh` *before* `plasmashell` starts. Roost snapshots every target file into `~/.local/state/roost/backups/settings-*` with SHA-256 manifests, writes the themed configs (`# BEGIN ROOST` blocks preserve unrelated lines in existing shell/Kitty configs), removes the one-shot hook, and rolls back automatically if any write fails.
5. **First-login panel layout & GUI rollback (`roost-first-login`)** — Once `plasmashell` starts, an autostart helper applies the color scheme, picks the landscape or portrait wallpaper crop for each monitor's aspect ratio, builds the 28 px floating top panel, and posts a confirmation notification with the backup path. Reopening **`Roost Installer`** lets you queue any earlier backup for restoration (and optionally restore your previous login shell) without touching a terminal.

## Themes

Every theme pairs custom landscape (`16:9`) and portrait (`1080×1920`) artwork with matching color schemes across KDE Plasma, Kitty, Rofi (`Meta+Space`), Fish, Zsh, Starship, and Fresh. Full-size wallpapers live in [assets/themes](assets/themes) and [assets/home/.local/share/izzet-pigeons](assets/home/.local/share/izzet-pigeons).

Once installed, press **`Super+Ctrl+M`** to toggle the keyboard-driven **`Roost Theme`** switcher from anywhere—without re-running package checks or logging out—or launch **`Roost Theme`** from your application menu, choose **Switch desktop theme now** in **`Roost Installer`**, or run:

```sh
roost-theme --list     # list all 20 themes and mark the active one
roost-theme grixis     # apply a theme immediately from the terminal
roost-theme --rofi     # fuzzy-pick a theme via Rofi dmenu
```

![Ten two-color pigeon themes from Ravnica](assets/themes/ravnica-gallery.png)

![Ten three-color pigeon themes from Alara and Tarkir](assets/themes/three-color-gallery.png)

## Supported systems

Supports **CachyOS**, **Arch Linux**, **Debian 13+**, and **Fedora** on **x86_64 KDE Plasma 6.3 or newer**, plus KDE derivatives that report those base distributions in `/etc/os-release` `ID_LIKE` (such as EndeavourOS, Nobara, and PikaOS).

## Install without a terminal

1. Copy or clone `roost` into your home folder (avoid running directly off FAT/exFAT removable media, which strips launcher permissions).
2. Double-click **`Roost Installer`** in Dolphin and allow Plasma to run it.
3. Choose your device profile, theme, and optional applications, review the package plan, and choose **Install**.
4. Choose **Log out now…** and sign back in to apply your desktop profile.

On Debian systems without `pkexec`, install `ksshaskpass` or `kdialog` if neither is already present so `sudo` can display a graphical password prompt. AUR packages remain disabled in the GUI because `yay` PKGBUILD diffs require terminal review.

## Preview or install from a terminal

Preview any profile and theme without installing packages or changing settings:

```sh
git clone https://github.com/mattskrzypek/roost.git
cd roost
bash install.sh --profile pc --theme temur --plan
```

For an interactive terminal install:

1. Sign out of Plasma, press **Ctrl+Alt+F3**, and sign in as your normal user.
2. Run `bash install.sh` from the project directory (or `bash install.sh --plain` for line-based prompts).
3. Confirm your distribution, device profile, theme, and optional applications, review the package-manager prompts, and sign back into Plasma. Open Kitty with **Super+Enter** or launch **Kitty Workbench** for Fish and Fresh side by side.

Izzet is the default theme. Pass `--apps none` for core tools only, `--keep-login-shell` to keep your current shell, or `--save-selection` / `--selection` to save and replay application IDs across distributions.

To restore managed settings from a terminal, sign out of Plasma and run:

```sh
bash restore.sh ~/.local/state/roost/backups/settings-EXAMPLE
```

Earlier installations created under `~/.local/state/cachyosdotfiles` or `~/.local/state/pigeondotfiles` migrate automatically on the next install or restore.

## Validation

```sh
shellcheck install.sh restore.sh tests/plasma-smoke.sh assets/home/.local/bin/roost-first-login assets/home/.local/bin/roost-theme
pyright
python -B tests/software-smoke.py
python -B tests/tui-smoke.py
python -B tests/gui-smoke.py --fresh "$HOME/.local/share/fresh-editor/fresh"
python -B tests/smoke.py --fresh "$HOME/.local/share/fresh-editor/fresh"
python -B tests/themes-smoke.py "$HOME/.local/share/fresh-editor/fresh"
bash tests/plasma-smoke.sh pc "$HOME/.local/share/fresh-editor/fresh"
bash tests/plasma-smoke.sh thinkpad "$HOME/.local/share/fresh-editor/fresh" temur
```

All smoke tests run against disposable temporary homes, and `plasma-smoke.sh` verifies first-login panel, wallpaper, shortcut, and KWin script setup inside an isolated Wayland session.
