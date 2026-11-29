"""Exercise the GUI installer's root helper, request checks, next-login hook, restore queue and wizard pages."""
import argparse
import json
import os
from pathlib import Path
import pwd
import shlex
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from common import STATE
from configure import Desktop, ROOT
from gui_install import load
from pending import HOOK, REPORT, Request, apply_pending, hook_text, pending_dir, stage, stage_restore
from platforms import Host, qt_dbus, version
import privileged
from privileged import install_command
from software import catalog, expand
from upstream import download_extras, download_fresh


def expect_error(function, *arguments) -> None:
    try:
        function(*arguments)
    except (ValueError, RuntimeError, OSError):
        return
    raise AssertionError(f'{function.__name__}{arguments} should have failed')


def check_privileged() -> None:
    assert install_command('arch', ['fish', 'kitty'])[:4] == ['/usr/bin/pacman', '-Syu', '--needed', '--noconfirm']
    assert '--yes' in install_command('debian', ['fish']) and '--no-remove' in install_command('debian', ['fish'])
    assert '--assumeyes' in install_command('fedora', ['fish'])
    for bad in (['-oDebug::pkgProblemResolver=1'], ['fish;id'], [], ['fish-'], ['zsh+'], ['evil.rpm']):
        expect_error(install_command, 'debian', bad)
    account = pwd.getpwuid(os.getuid())
    shell = '/bin/smoke-test-shell'
    apt_update = ['/usr/bin/apt-get', 'update']
    apt_install = ['/usr/bin/apt-get', '--no-remove', '--yes', 'install']
    pacman = ['/usr/bin/pacman', '-Syu', '--needed', '--noconfirm', '--']
    with patch('privileged.os.geteuid', return_value=0), patch.dict(os.environ, {'SUDO_UID': str(account.pw_uid)}, clear=True):
        for host, arguments, expected in (
            (Host('debian', 'debian', '13', 'debian'), ['--bootstrap-pyside'],
             [apt_update, [*apt_install, 'python3-pyside6.qtwidgets']]),
            (Host('debian', 'debian', '13', 'debian'), ['fish'], [apt_update, [*apt_install, 'fish']]),
            (Host('arch', 'arch', '', 'arch'), ['--bootstrap-pyside'], [[*pacman, 'pyside6']]),
            (Host('arch', 'arch', '', 'arch'), ['fish'], [[*pacman, 'fish']]),
        ):
            with patch('privileged.detect', return_value=host), patch('privileged.subprocess.run') as run, \
                 patch.object(sys, 'argv', ['privileged.py', *arguments]):
                privileged.main()
                assert [entry.args[0] for entry in run.call_args_list] == expected
        with patch('privileged.Path.read_text', return_value=f'{shell}\nrelative\n'), \
             patch('privileged.subprocess.run') as run:
            for invalid in ('relative', '/bin/unlisted'):
                with patch.object(sys, 'argv', ['privileged.py', '--restore-shell', invalid]):
                    expect_error(privileged.main)
            run.assert_not_called()
            with patch.object(sys, 'argv', ['privileged.py', '--restore-shell', shell]):
                privileged.main()
            run.assert_called_once_with(['/usr/sbin/usermod', '--shell', shell, '--', account.pw_name],
                                        check=True, stdin=subprocess.DEVNULL)


def check_elevation(home: Path) -> None:
    import elevate
    source = home / 'askpass source.py'
    source.write_bytes(elevate.ASKPASS.read_bytes())
    source.chmod(0o444)
    with patch('elevate.Path.home', return_value=home), patch('elevate.ASKPASS', source), \
         patch('elevate.shutil.which', side_effect=lambda name: f'/usr/bin/{name}' if name == 'sudo' else None):
        command, environment = elevate.root_command(['/usr/bin/true'])
        assert command == ['sudo', '--askpass', '--', '/usr/bin/true'], command
        saved = home / STATE / 'askpass.py'
        assert environment['SUDO_ASKPASS'] == str(saved) and saved.stat().st_mode & 0o777 == 0o700
        assert saved.read_bytes() == source.read_bytes() and source.stat().st_mode & 0o777 == 0o444
    with patch('elevate.shutil.which', side_effect=lambda name: f'/usr/bin/{name}'):
        assert elevate.root_command(['/usr/bin/true'])[0] == ['pkexec', '/usr/bin/true']
    with patch('elevate.shutil.which', return_value=None):
        expect_error(elevate.root_command, ['/usr/bin/true'])


def check_original_shell(room: Path) -> None:
    from gui_install import original_shell
    assert original_shell(room, '/bin/bash') == '/bin/bash'
    assert original_shell(room, '/usr/bin/fish') == '/bin/bash', 'a retry must keep the first recorded shell'


def check_requests() -> None:
    _, _, options = catalog(ROOT)
    arch = Host('arch', 'cachyos', '', 'cachyos')
    aur = next(key for key, app in options.items() if app.channel == 'aur')
    request = {'profile': 'pc', 'theme': 'simic', 'apps': ['gimp'], 'fish': True}
    assert load(request, options, arch)[2] == {'gimp'}
    for broken in ({**request, 'apps': [aur]}, {**request, 'theme': 'phyrexia'}, {**request, 'extra': 1},
                   {**request, 'apps': ['fish']}, {**request, 'fish': 'yes'}):
        expect_error(load, broken, options, arch)


def source_hook(home: Path) -> None:
    environment = {**os.environ, 'HOME': str(home)}
    output = subprocess.run(['/bin/sh', '-c', f'. "{home / HOOK}"; echo SENTINEL'], capture_output=True, text=True,
                            env=environment, check=True)
    assert output.stdout == 'SENTINEL\n', output.stdout
    assert output.stderr == '', output.stderr


def check_hook_is_silent(room: Path) -> None:
    """Plasma parses the env scripts' stdout as variables, so the hook must print nothing, even when the
    script it calls is noisy or has been moved away. A stand-in script keeps the real request untouched."""
    home = Path(room) / "hook home's 50% dir"
    root = pending_dir(home) / 'runtime'
    (root / 'scripts').mkdir(parents=True)
    (root / 'scripts/pending.py').write_text('import sys\nprint("LEAK-OUT")\nprint("LEAK-ERR", file=sys.stderr)\n')
    (pending_dir(home) / 'request.json').write_text('{}')
    (home / HOOK).parent.mkdir(parents=True)
    (home / HOOK).write_text(hook_text(home))
    source_hook(home)
    log = (home / STATE / 'pending-apply.log').read_text()
    assert 'LEAK-OUT' in log and 'LEAK-ERR' in log, log
    shutil.rmtree(root)
    source_hook(home)
    assert 'no longer exists' in (home / STATE / 'pending-apply.log').read_text()
    assert not (home / HOOK).exists(), 'a hook with a missing runtime must remove itself'


def staged_apply(home: Path) -> dict[str, object]:
    scripts = pending_dir(home) / 'runtime/scripts'
    entry = ('import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); '
             'from pending import apply_pending; apply_pending(Path.home())')
    subprocess.run([sys.executable, '-B', '-c', entry, str(scripts)], check=True,
                   env={**os.environ, 'HOME': str(home)})
    return json.loads((home / STATE / 'pending-result.json').read_text())


def check_report(home: Path) -> None:
    desktop = home / REPORT
    subprocess.run(['desktop-file-validate', str(desktop)], check=True)
    exec_line = next(line for line in desktop.read_text().splitlines() if line.startswith('Exec='))
    python, no_cache, script, action = shlex.split(exec_line.removeprefix('Exec='))
    assert Path(script) == pending_dir(home) / 'runtime/scripts/pending.py' and action == 'report'
    # Only replace the modal response. The staged script runs its normal entry point and report cleanup.
    dismiss = ('import runpy, sys; from unittest.mock import patch; script = sys.argv.pop(1); '
               'modal = patch("PySide6.QtWidgets.QMessageBox.information").start(); '
               'runpy.run_path(script, run_name="__main__"); modal.assert_called_once()')
    subprocess.run([python, no_cache, '-c', dismiss, script, action], check=True,
                   env={**os.environ, 'HOME': str(home), 'QT_QPA_PLATFORM': 'offscreen',
                        'DBUS_SESSION_BUS_ADDRESS': 'unix:path=/nonexistent'})
    assert not desktop.exists() and not pending_dir(home).exists()
    assert not (home / STATE / 'pending-result.json').exists()


def check_pending(fresh: Path) -> None:
    desktop = Desktop('cachyos', version('kwin_wayland'), version('kitty'), qt_dbus())
    with TemporaryDirectory(prefix='roost-gui-') as room:
        home = Path(room) / 'gui home'
        (home / '.config').mkdir(parents=True)
        kwinrc = home / '.config/kwinrc'
        kwinrc.write_text('[Compositing]\nSomeLocalValue=true\n')
        downloads = Path(room) / 'downloads'
        downloads.mkdir()
        for name in ('fresh', 'install-receipt.toml', 'LICENSE'):
            shutil.copy2(fresh.parent / name, downloads / name)
        (downloads / 'fresh-editor.tar.gz').write_bytes(b'archive')
        request: Request = {
            'distro': 'cachyos', 'profile': 'thinkpad', 'theme': 'simic', 'apps': ['kitty'],
            'login_shell': '/bin/bash', 'extras': {},
            'desktop': {'kwin': list(desktop.kwin), 'kitty': list(desktop.kitty), 'qdbus': desktop.qdbus},
        }
        checkout = Path(room) / 'temporary checkout'
        shutil.copytree(ROOT / 'scripts', checkout / 'scripts')
        shutil.copytree(ROOT / 'assets/home', checkout / 'assets/home')
        shutil.copytree(ROOT / 'assets/themes/simic', checkout / 'assets/themes/simic')
        (checkout / 'assets/themes/unused').mkdir()
        stage(home, request, downloads, checkout)
        shutil.rmtree(checkout)
        assert not (pending_dir(home) / 'downloads/fresh-editor.tar.gz').exists()
        assert str(pending_dir(home) / 'runtime/scripts/pending.py') in (home / HOOK).read_text()
        assert {path.name for path in (pending_dir(home) / 'runtime/assets/themes').iterdir()} == {'simic'}
        assert 'exit' not in (home / HOOK).read_text()
        outcome = staged_apply(home)
        assert outcome['ok'] and outcome['action'] == 'apply', outcome
        backup = Path(str(outcome['backup']))
        assert (backup / 'login-shell').read_text() == '/bin/bash\n'
        assert 'Number=4' in kwinrc.read_text() and 'SomeLocalValue=true' in kwinrc.read_text()
        assert (home / '.local/share/color-schemes/SimicPigeons.colors').is_file()
        assert not (home / HOOK).exists() and not (pending_dir(home) / 'request.json').exists()
        check_report(home)

        shutil.copytree(ROOT / 'scripts', checkout / 'scripts')
        stage_restore(home, backup, checkout)
        shutil.rmtree(checkout)
        expect_error(stage_restore, home, Path(room), ROOT)
        restored = staged_apply(home)
        assert restored == {'ok': True, 'action': 'restore', 'backup': str(backup)}, restored
        assert kwinrc.read_text() == '[Compositing]\nSomeLocalValue=true\n'
        assert not (home / '.local/share/fresh-editor/fresh').exists()
        check_report(home)

        (pending_dir(home)).mkdir(parents=True)
        (pending_dir(home) / 'request.json').write_text('{"action": "restore", "backup": "/etc"}')
        (home / HOOK).write_text('# stale hook\n')
        try:
            apply_pending(home)
            raise AssertionError('A bad restore request should fail')
        except ValueError:
            pass
        assert not (home / HOOK).exists(), 'a failed apply must not repeat on every login'

        stage(home, {**request, 'desktop': {}}, downloads, ROOT)
        try:
            apply_pending(home)
            raise AssertionError('A request without staged versions should fail')
        except ValueError:
            pass
        assert not (home / HOOK).exists()
        failed = json.loads((home / STATE / 'pending-result.json').read_text())
        assert not failed['ok'] and failed['action'] == 'apply', failed

        # A failed copy while staging leaves the queue that was already there intact.
        stage(home, request, downloads, ROOT)
        with patch('pending.staged_desktop', side_effect=KeyboardInterrupt):
            try:
                apply_pending(home)
                raise AssertionError('An interrupted apply must propagate the interruption')
            except KeyboardInterrupt:
                pass
        assert json.loads((home / STATE / 'pending-result.json').read_text())['ok'] is False
        stage(home, request, downloads, ROOT)
        before = (pending_dir(home) / 'request.json').read_text()
        with patch('pending.shutil.copytree', side_effect=OSError(28, 'No space left on device')):
            expect_error(stage, home, {**request, 'theme': 'temur'}, downloads, ROOT)
        assert (pending_dir(home) / 'request.json').read_text() == before and (home / HOOK).is_file()
        assert not [item for item in pending_dir(home).parent.iterdir() if item.name.startswith(('pending-new-', 'pending-old-'))]


def check_launcher(room: Path) -> None:
    """Without Qt for Python the launcher asks polkit for the distro package, and reports a refusal without Qt."""
    import gui_launcher
    command = ['pkexec', '/usr/bin/python3', '-B', str(ROOT / 'scripts/privileged.py'), '--bootstrap-pyside']
    with patch('gui_launcher.LOG', room / 'gui.log'), patch('gui_launcher.Path.home', return_value=room), \
         patch('gui_launcher.has_pyside', return_value=False), patch('elevate.shutil.which', return_value='/usr/bin/pkexec'), \
         patch('gui_launcher.subprocess.run', return_value=subprocess.CompletedProcess(command, 126)) as run, \
         patch('gui_launcher.tell') as tell, patch('gui_launcher.os.execv') as launch:
        gui_launcher.main()
        launch.assert_not_called()
        assert run.call_args.args[0] == command
        assert 'exit 126' in tell.call_args.args[1]


def check_wizard(home: Path) -> None:
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from PySide6.QtWidgets import QApplication, QWizard
    import gui
    app = QApplication.instance() or QApplication([])
    wizard = gui.Installer(Host('debian', 'debian', '13', 'debian'), None)
    wizard.show()
    assert wizard.currentId() == gui.INTRO and wizard.currentPage().isComplete()
    wizard.next()
    assert wizard.currentId() == gui.PROFILE
    profile = wizard.currentPage().findChild(gui.QRadioButton, 'thinkpad')
    assert profile is not None
    profile.setChecked(True)
    wizard.next()
    assert wizard.currentId() == gui.THEME and wizard.profile == 'thinkpad'
    wizard.next()
    assert wizard.currentId() == gui.APPS and wizard.theme == 'izzet'
    page = wizard.currentPage()
    assert isinstance(page, gui.AppsPage)
    categories, defaults, _ = catalog(ROOT)
    expected = expand(categories, defaults['thinkpad'])
    assert page.checked() == expected, page.checked() ^ expected
    items = {child.data(0, gui.Qt.ItemDataRole.UserRole): child
             for group in page.groups() for child in gui.children(group)}
    page.filter.setText('  EdGeTX  ')
    assert {key for key, item in items.items() if not item.isHidden()} == {'edgetx'}
    assert sum(not group.isHidden() for group in page.groups()) == 1
    page.filter.setText('FLATPAK')
    flatpaks = {key for key in items if wizard.channels[key] == 'Flatpak'}
    expected_visible = {key for key, item in items.items()
                        if any('flatpak' in value.casefold() for value in (item.text(0), key, item.text(1)))}
    visible = {key for key, item in items.items() if not item.isHidden()}
    assert flatpaks and visible == expected_visible, (visible, expected_visible)
    assert page.checked() == expected
    page.filter.clear()
    assert all(not item.isHidden() for item in items.values()) and page.checked() == expected
    page.filter.setText('EdgeTX')
    wizard.profile = 'pc'
    page.initializePage()
    assert not page.filter.text() and page.checked() == expand(categories, defaults['pc'])
    wizard.profile = 'thinkpad'
    page.initializePage()
    wizard.next()
    assert wizard.currentId() == gui.REVIEW and wizard.selected == expected
    review = wizard.currentPage()
    assert isinstance(review, gui.ReviewPage)
    html = review.text.toPlainText()
    assert 'Native packages' in html and 'Device: thinkpad' in html and 'Login shell: Fish' in html
    assert 'APT refreshes package metadata' in html
    assert wizard.button(QWizard.WizardButton.CommitButton).text() == 'Install'
    with patch.object(gui.QProcess, 'start'):
        wizard.next()
    install = wizard.currentPage()
    assert isinstance(install, gui.InstallPage)
    assert wizard.button(QWizard.WizardButton.CancelButton).isEnabled()
    for chunk in (b'::st', b'ep Downloading\r', b'\nCaf\xc3', b'\xa9\r\nLast line'):
        install.feed_output(chunk)
    assert install.label.text() == '<b>Downloading</b>' and install.log.toPlainText() == 'Café'
    with patch.object(install, 'read'):
        install.done(0, gui.QProcess.ExitStatus.NormalExit)
    assert install.log.toPlainText() == 'Café\nLast line'
    assert install.finished_ok and not wizard.button(QWizard.WizardButton.CancelButton).isEnabled()
    wizard.next()
    assert wizard.currentId() == gui.DONE

    broken = gui.Installer(Host('debian', 'debian', '12', 'debian'),
                           'This profile requires Debian 13 or later with Plasma 6.')
    broken.show()
    intro = broken.currentPage()
    assert isinstance(intro, gui.IntroPage) and not intro.install.isEnabled()

    backup = home / STATE / 'backups/settings-test'
    backup.mkdir(parents=True)
    (backup / 'manifest.json').write_text('[]')
    (backup / 'login-shell').write_text('/bin/smoke-test-shell\n')
    restore = gui.RestorePage()
    command = ['pkexec', '/usr/bin/python3', '-B', str(ROOT / 'scripts/privileged.py'),
               '--restore-shell', '/bin/smoke-test-shell']
    with patch('gui.Path.home', return_value=home), patch('gui.root_command', return_value=(command, {})) as elevate, \
         patch('gui.subprocess.run') as run:
        restore.initializePage()
        assert not restore.shell.isHidden() and restore.shell.isEnabled() and restore.shell.isChecked()
        assert restore.validatePage()
        elevate.assert_called_once_with(command[1:])
        assert run.call_args.args[0] == command
        assert json.loads((pending_dir(home) / 'request.json').read_text())['backup'] == str(backup)

    (home / '.config/roost').mkdir(parents=True, exist_ok=True)
    (home / '.config/roost/panel.js').write_text('const wallpaper = "file:///tmp/.local/share/izzet-pigeons/";\nprint("Izzet Pigeons desktop ready.");\n')
    with patch('gui.Path.home', return_value=home):
        switcher = gui.Installer(Host('debian', 'debian', '13', 'debian'), None)
        switcher.show()
        intro_page = switcher.currentPage()
        assert isinstance(intro_page, gui.IntroPage) and intro_page.switch_theme.isEnabled()
        intro_page.switch_theme.setChecked(True)
        switcher.next()
        assert switcher.currentId() == gui.THEME and switcher.theme_only
        theme_page = switcher.currentPage()
        assert isinstance(theme_page, gui.ThemePage)
        for row in range(theme_page.list.count()):
            item = theme_page.list.item(row)
            assert item is not None
            if item.data(gui.Qt.ItemDataRole.UserRole) == 'temur':
                theme_page.list.setCurrentRow(row)
        switcher.next()
        assert switcher.currentId() == gui.DONE
        done_page = switcher.currentPage()
        assert isinstance(done_page, gui.DonePage) and done_page.logout_button.isHidden()
        assert json.loads((home / '.config/roost/theme-state.json').read_text())['theme'] == 'temur'
        assert (home / '.local/share/temur-pigeons/wallpaper.png').is_file()

    import theme_switch
    picker = theme_switch.create_gui_window(home, ROOT / 'assets')
    picker.show()
    filter_box = picker.findChild(gui.QLineEdit, 'themeFilter')
    theme_grid = picker.findChild(gui.QListWidget, 'themeGrid')
    preview_btn = picker.findChild(gui.QPushButton, 'previewButton')
    apply_btn = picker.findChild(gui.QPushButton, 'applyCloseButton')
    assert filter_box is not None and theme_grid is not None and preview_btn is not None and apply_btn is not None
    filter_box.setText('grixis')
    current_item = theme_grid.currentItem()
    assert current_item is not None and current_item.data(gui.Qt.ItemDataRole.UserRole) == 'grixis'
    preview_btn.click()
    assert picker.isVisible() and theme_switch.current_theme(home) == 'grixis'
    filter_box.setText('simic')
    apply_btn.click()
    assert not picker.isVisible() and theme_switch.current_theme(home) == 'simic'
    app.processEvents()


def check_upstream_bundles(room: Path, fresh: Path) -> None:
    import hashlib
    import io
    import tarfile

    archive_bytes = io.BytesIO()
    with tarfile.open(fileobj=archive_bytes, mode='w:gz') as tar:
        tool = b'#!/bin/sh\nif [ "$1" = "--version" ]; then echo "SampleTool 1.2.3"; exit 0; fi\ncat "$(dirname "$0")/bundle/plugin.js"\n'
        info = tarfile.TarInfo('SampleCLI')
        info.size = len(tool)
        info.mode = 0o755
        tar.addfile(info, io.BytesIO(tool))
        plugin = b'loaded-bundle-ok\n'
        pinfo = tarfile.TarInfo('Sample.bundle/plugin.js')
        pinfo.size = len(plugin)
        pinfo.mode = 0o644
        tar.addfile(pinfo, io.BytesIO(plugin))
    raw_tar = archive_bytes.getvalue()
    sha = hashlib.sha256(raw_tar).hexdigest()

    fake_root = room / 'fake-root'
    (fake_root / 'manifests').mkdir(parents=True)
    (fake_root / 'manifests/upstream.json').write_text(json.dumps({
        'sample-cli': {
            'url': 'https://github.com/example/sample/releases/download/v1.2.3/sample.tar.gz',
            'sha256': sha,
            'members': {'SampleCLI': '.local/share/sample-cli/sample'},
            'prefixes': {'Sample.bundle/': '.local/share/sample-cli/bundle/'},
            'wrappers': {'.local/bin/sample': '.local/share/sample-cli/sample'},
            'verify': ['.local/share/sample-cli/sample', '--version', 'SampleTool 1.2.3'],
        }
    }))
    downloads = room / 'bundle-downloads'
    downloads.mkdir()
    for name in ('fresh', 'install-receipt.toml', 'LICENSE'):
        shutil.copy2(fresh.parent / name, downloads / name)

    def fake_download(_url: str, _checksum: str, dest: Path) -> None:
        dest.write_bytes(raw_tar)

    with patch('upstream.check_download', side_effect=fake_download):
        extras = download_extras(fake_root, downloads, ['sample-cli'])
    assert '.local/bin/sample' in extras and '.local/share/sample-cli/bundle/plugin.js' in extras

    home = room / 'bundle-home'
    (home / '.config').mkdir(parents=True)
    desktop = Desktop('cachyos', version('kwin_wayland'), version('kitty'), qt_dbus())
    request: Request = {
        'distro': 'cachyos', 'profile': 'thinkpad', 'theme': 'izzet', 'apps': ['kitty'],
        'login_shell': None,
        'extras': {rel: path.relative_to(downloads).as_posix() for rel, path in extras.items()},
        'desktop': {'kwin': list(desktop.kwin), 'kitty': list(desktop.kitty), 'qdbus': desktop.qdbus},
    }
    stage(home, request, downloads, ROOT)
    outcome = staged_apply(home)
    assert outcome['ok']
    out = subprocess.check_output([str(home / '.local/bin/sample')], text=True, env={**os.environ, 'HOME': str(home)})
    assert out == 'loaded-bundle-ok\n'
    from restore import restore
    restore(home, Path(str(outcome['backup'])))
    assert not (home / '.local/bin/sample').exists()
    assert not (home / '.local/share/sample-cli').exists()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fresh', type=Path)
    args = parser.parse_args()
    check_privileged()
    check_requests()
    with TemporaryDirectory(prefix='roost-hook-') as room:
        check_elevation(Path(room))
        check_hook_is_silent(Path(room))
        check_original_shell(Path(room))
    with TemporaryDirectory(prefix='roost-fresh-') as room:
        fresh_bin = args.fresh if args.fresh else download_fresh(ROOT, Path(room))
        check_pending(fresh_bin)
        check_upstream_bundles(Path(room), fresh_bin)
    with TemporaryDirectory(prefix='roost-launcher-') as room:
        check_launcher(Path(room))
    with TemporaryDirectory(prefix='roost-wizard-') as room:
        check_wizard(Path(room))
    print('GUI installer smoke test passed.')


if __name__ == '__main__':
    main()
