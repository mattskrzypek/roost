# Pigeon Desktop

A KDE Plasma workstation installer with 20 illustrated pigeon themes, paired portrait and landscape wallpapers, matching colors for Plasma, Kitty, Fish, Starship, and Fresh, and both graphical and terminal installers.

![Ten two-color pigeon themes from Ravnica](assets/themes/ravnica-gallery.png)

![Ten three-color pigeon themes from Alara and Tarkir](assets/themes/three-color-gallery.png)

## Supported systems

Supports **CachyOS**, **Arch Linux**, **Debian 13+**, and **Fedora** on **x86_64 KDE Plasma 6.3 or newer**, plus KDE derivatives that report those base distributions in `/etc/os-release` `ID_LIKE` (such as EndeavourOS, Nobara, and PikaOS).

## Install without a terminal

Use the graphical installer directly from a running KDE Plasma desktop—for example, from a folder copied off a USB drive onto a freshly installed machine:

1. Copy or clone `pigeon-desktop` into your home folder (avoid running directly off FAT/exFAT removable media, which strips launcher permissions).
2. Double-click **`Pigeon Installer`** in Dolphin and allow Plasma to run it. On first launch, an administrator prompt installs Qt for Python (`pyside6`, `python3-pyside6.qtwidgets`, or `python3-pyside6`) if needed.
3. Choose a device profile (`pc` or `thinkpad`), pick one of the 20 themes, filter or toggle optional applications, and review the resolved package plan.
4. Choose **Install** and enter your password once for native packages and the Fish login shell. User-scoped Flatpaks install without root, and pinned releases are verified by SHA-256 over HTTPS.
5. Choose **Log out now…** and sign back in. Staged settings apply before `plasmashell` starts, with a full backup of every replaced file under `~/.local/state/pigeondotfiles/backups/`.

Staging is self-contained under `~/.local/state/pigeondotfiles/`, so moving or deleting the checkout folder before logging back in will not interrupt setup. On Debian systems without `pkexec`, install `ksshaskpass` or `kdialog` if neither is already present so `sudo` can display a graphical password prompt. AUR packages remain disabled in the GUI because `yay` PKGBUILD diffs require terminal review.

To roll back from the desktop, reopen **`Pigeon Installer`** and choose **Restore settings from an earlier backup** (with an option to restore your previous login shell at the same time).

## Preview or install from a terminal

Preview any profile and theme without installing packages or changing settings:

```sh
git clone https://github.com/mattskrzypek/pigeon-desktop.git
cd pigeon-desktop
bash install.sh --profile pc --theme temur --plan
```

For an interactive terminal install:

1. Sign out of Plasma, press **Ctrl+Alt+F3**, and sign in as your normal user.
2. Run `bash install.sh` from the project directory (or `bash install.sh --plain` for line-based prompts).
3. Confirm your distribution, device profile, theme, and optional applications, review the package-manager prompts, and sign back into Plasma. Open Kitty with **Super+Enter** or launch **Kitty Workbench** for Fish and Fresh side by side.

Izzet is the default theme. Pass `--apps none` for core tools only, `--keep-login-shell` to keep your current shell, or `--save-selection` / `--selection` to save and replay application IDs across distributions. Full-size wallpapers live in [assets/themes](assets/themes) and [assets/home/.local/share/izzet-pigeons](assets/home/.local/share/izzet-pigeons).

To restore managed settings from a terminal, sign out of Plasma and run:

```sh
bash restore.sh ~/.local/state/pigeondotfiles/backups/settings-EXAMPLE
```

Earlier installations created under `~/.local/state/cachyosdotfiles` migrate automatically on the next install or restore.

## Validation

```sh
shellcheck install.sh restore.sh tests/plasma-smoke.sh assets/home/.local/bin/pigeondotfiles-first-login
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
