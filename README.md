# Pigeon Desktop

A KDE Plasma workstation installer with 20 illustrated pigeon themes, paired portrait and landscape wallpapers, and matching colors for Kitty, Fish, Starship, and Fresh.

![Ten two-color pigeon themes from Ravnica](assets/themes/ravnica-gallery.png)

![Ten three-color pigeon themes from Alara and Tarkir](assets/themes/three-color-gallery.png)

## Preview a setup

The installer supports CachyOS, Arch, Debian, and Fedora on x86-64 KDE Plasma 6.3 or newer. Preview a profile without installing packages or changing settings.

```sh
git clone https://github.com/mattskrzypek/pigeon-desktop.git
cd pigeon-desktop
bash install.sh --profile pc --theme temur --plan
```

## Install

1. Sign out of Plasma. Press **Ctrl+Alt+F3** and sign in as your normal user.
2. Run `bash install.sh` from the project directory. Choose a device profile, theme, and optional applications, then review the resolved package plan. Use `--plain` for line-based prompts.
3. Review the package-manager prompts. Sign back into Plasma to apply the panel, wallpaper, and color scheme. Open Kitty with **Super+Enter**.

Izzet is the default theme. For core tools only, pass `--apps none`. To preserve your login shell, pass `--keep-login-shell`. Use a display with more terminal rows or **PgDn** to see more themes. Full-size wallpapers are in [assets/themes](assets/themes) and [the Izzet asset folder](assets/home/.local/share/izzet-pigeons).

Setup replaces the primary panel widgets when the desktop layout revision changes. The installer prints the backup directory. To restore managed settings, sign out of Plasma and run `bash restore.sh /path/to/backup`. Package installations and changes to the login shell are separate from settings restoration. The backup records the previous shell in `login-shell` when setup changes it.

## Validation

Run `python -B tests/tui-smoke.py` and `python -B tests/software-smoke.py` to exercise navigation and plans. Run `python -B tests/smoke.py` for installation and rollback in temporary homes. On a test host with Plasma and Kitty, `bash tests/plasma-smoke.sh thinkpad /path/to/fresh temur` checks first login in an isolated KWin and D-Bus session.
