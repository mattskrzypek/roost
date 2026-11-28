"""Graphical Roost Installer: the same choices as install.py, without a terminal, from inside Plasma."""
import codecs
from collections.abc import Iterator
import json
import os
from pathlib import Path
import pwd
import subprocess
import sys
from tempfile import NamedTemporaryFile

from PySide6.QtCore import QProcess, QSize, Qt, QTimer
from PySide6.QtGui import QFont, QIcon, QImageReader, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
    QPlainTextEdit, QProgressBar, QPushButton, QRadioButton, QTextBrowser, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
    QWizard, QWizardPage,
)

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import STATE, migrate_state
from configure import ROOT
from elevate import root_command
from pending import HOOK, pending_dir, stage_restore
from plan import Plan, mapping, resolve, source
from platforms import Host, detect, qt_dbus, validate_host
from software import App, catalog, expand
from theme_switch import current_theme, resolve_wallpaper_source, switch_theme
from themes import DEFAULT_THEME, THEMES

INTRO, RESTORE, PROFILE, THEME, APPS, REVIEW, INSTALL, DONE = range(8)
CATEGORY_NAMES = {'manual-setup': 'Manual setup (instructions only)'}
WORDS = {'ai': 'AI', 'aur': 'AUR', 'cad': 'CAD', 'fpv': 'FPV', 'cachyos': 'CachyOS'}


def category_name(category: str) -> str:
    if category in CATEGORY_NAMES:
        return CATEGORY_NAMES[category]
    words = [WORDS.get(word, word) for word in category.split('-')]
    return ' '.join([words[0][:1].upper() + words[0][1:], *words[1:]])


def children(parent: QTreeWidgetItem) -> Iterator[QTreeWidgetItem]:
    for index in range(parent.childCount()):
        child = parent.child(index)
        assert child is not None
        yield child


def wallpaper(theme_id: str) -> Path:
    return resolve_wallpaper_source(Path.home(), theme_id, 'wallpaper.png', ROOT / 'assets')


def backups(home: Path) -> list[Path]:
    folder = home / STATE / 'backups'
    if not folder.is_dir():
        return []
    return sorted((item for item in folder.iterdir() if (item / 'manifest.json').is_file()),
                  key=lambda item: item.stat().st_mtime, reverse=True)


def log_out() -> None:
    """Show Plasma's own logout confirmation, so unsaved work elsewhere is not lost."""
    qdbus = qt_dbus()
    for call in (['org.kde.LogoutPrompt', '/LogoutPrompt', 'org.kde.LogoutPrompt.promptLogout'],
                 ['org.kde.Shutdown', '/Shutdown', 'org.kde.Shutdown.logout']):
        if subprocess.run([qdbus, *call], check=False, capture_output=True).returncode == 0:
            return
    QMessageBox.information(None, 'Log out', 'Log out from the application launcher to finish setup.')


class Installer(QWizard):
    def __init__(self, host: Host, host_error: str | None) -> None:
        super().__init__()
        self.host, self.host_error = host, host_error
        self.categories, self.defaults, self.apps = catalog(ROOT)
        packages = mapping(ROOT, host)
        self.channels: dict[str, str] = {key: source(host, packages, key, app)[0] for key, app in self.apps.items()}
        self.profile = 'pc'
        self.theme = DEFAULT_THEME
        self.theme_only = False
        self.fish = True
        self.selected: set[str] = set()
        self.setWindowTitle('Roost Installer')
        self.setWizardStyle(QWizard.WizardStyle.ModernStyle)
        self.setOption(QWizard.WizardOption.NoBackButtonOnLastPage)
        self.setOption(QWizard.WizardOption.NoCancelButtonOnLastPage)
        self.resize(900, 680)
        for page_id, page in ((INTRO, IntroPage()), (RESTORE, RestorePage()), (PROFILE, ProfilePage()),
                              (THEME, ThemePage()), (APPS, AppsPage()), (REVIEW, ReviewPage()),
                              (INSTALL, InstallPage()), (DONE, DonePage())):
            self.setPage(page_id, page)

    def plan(self) -> Plan:
        return resolve(ROOT, self.host, self.apps, self.selected)

    def reject(self) -> None:
        page = self.currentPage()
        if isinstance(page, InstallPage) and page.running():
            answer = QMessageBox.question(self, 'Installation in progress',
                                          'Packages may still be installing. Close the installer anyway? '
                                          'A running package manager finishes on its own; settings will not be staged.')
            if answer != QMessageBox.StandardButton.Yes:
                return
        super().reject()


class Page(QWizardPage):
    def __init__(self, title: str, subtitle: str = '') -> None:
        super().__init__()
        self.setTitle(title)
        if subtitle:
            self.setSubTitle(subtitle)
        self.box = QVBoxLayout(self)

    def wizard(self) -> Installer:  # type: ignore[override]
        return super().wizard()  # type: ignore[return-value]


class IntroPage(Page):
    def __init__(self) -> None:
        super().__init__('Roost desktop setup', 'Set up the Roost desktop profile, themes, and applications on this computer.')
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.RichText)
        self.install = QRadioButton('Install or update the Roost desktop')
        self.switch_theme = QRadioButton('Switch desktop theme now (applies immediately, no logout)')
        self.restore = QRadioButton('Restore settings from an earlier backup')
        self.install.setChecked(True)
        for widget in (self.status, self.install, self.switch_theme, self.restore):
            self.box.addWidget(widget)
        self.box.addStretch()

    def initializePage(self) -> None:
        wizard = self.wizard()
        home = Path.home()
        lines = [f'<b>Detected:</b> {wizard.host.distribution} ({wizard.host.family})']
        if wizard.host_error:
            lines.append(f'<p style="color:#e05a5a"><b>This computer is not ready:</b> {wizard.host_error}</p>')
        if (pending_dir(home) / 'request.json').is_file():
            if (home / HOOK).is_file():
                lines.append('<p><b>A change is already waiting for your next login.</b> Running the installer '
                             'again replaces it.</p>')
            else:
                lines.append(f'<p style="color:#e05a5a"><b>The last queued change did not complete.</b> Details are in '
                             f'~/{STATE}/pending-apply.log. Running the installer again replaces it.</p>')
        lines.append('<p>You will be asked for your password once. Packages install now, and your desktop settings '
                     'apply the next time you log in. Every changed settings file is backed up first.</p>')
        self.status.setText(''.join(lines))
        self.switch_theme.setEnabled((home / '.config/roost/panel.js').is_file())
        self.restore.setEnabled(bool(backups(home)))
        self.install.setEnabled(wizard.host_error is None)
        if wizard.host_error:
            if self.switch_theme.isEnabled():
                self.switch_theme.setChecked(True)
            else:
                self.restore.setChecked(self.restore.isEnabled())

    def isComplete(self) -> bool:
        return any(button.isChecked() and button.isEnabled()
                   for button in (self.install, self.switch_theme, self.restore))

    def validatePage(self) -> bool:
        self.wizard().theme_only = self.switch_theme.isChecked()
        return True

    def nextId(self) -> int:
        if self.restore.isChecked():
            return RESTORE
        if self.switch_theme.isChecked():
            return THEME
        return PROFILE


class RestorePage(Page):
    def __init__(self) -> None:
        super().__init__('Restore previous settings',
                         'The chosen backup replaces every managed settings file at your next login. '
                         'Installed packages stay installed.')
        self.list = QListWidget()
        self.box.addWidget(self.list)
        self.shell = QCheckBox()
        self.shell.hide()
        self.box.addWidget(self.shell)
        self.backup_shell: str | None = None
        self.list.currentItemChanged.connect(self.update_shell)
        self.setCommitPage(True)
        self.setButtonText(QWizard.WizardButton.CommitButton, 'Restore at next login')

    def initializePage(self) -> None:
        self.list.clear()
        for item in backups(Path.home()):
            entry = QListWidgetItem(item.name)
            entry.setData(Qt.ItemDataRole.UserRole, str(item))
            self.list.addItem(entry)
        self.list.setCurrentRow(0)

    def isComplete(self) -> bool:
        return self.list.currentItem() is not None

    def update_shell(self, item: QListWidgetItem | None, _: QListWidgetItem | None) -> None:
        self.backup_shell = None
        if item is not None:
            record = Path(item.data(Qt.ItemDataRole.UserRole)) / 'login-shell'
            try:
                shell = record.read_text().strip()
                if shell != pwd.getpwuid(os.getuid()).pw_shell:
                    self.backup_shell = shell
            except FileNotFoundError:
                pass  # Backups only record a login shell if the installer changed it.
            except (OSError, ValueError) as error:
                QMessageBox.critical(self, 'Cannot read backup login shell', str(error))
        if self.backup_shell is not None:
            self.shell.setText(f'Also restore login shell ({self.backup_shell})')
        self.shell.setVisible(self.backup_shell is not None)
        self.shell.setEnabled(self.backup_shell is not None)
        self.shell.setChecked(self.backup_shell is not None)
        self.completeChanged.emit()

    def validatePage(self) -> bool:
        item = self.list.currentItem()
        assert item is not None
        backup = Path(item.data(Qt.ItemDataRole.UserRole))
        try:
            if self.backup_shell is not None and self.shell.isChecked():
                command, environment = root_command(['/usr/bin/python3', '-B', str(ROOT / 'scripts/privileged.py'),
                                                     '--restore-shell', self.backup_shell])
                subprocess.run(command, check=True, env=environment, stdin=subprocess.DEVNULL,
                               capture_output=True, text=True)
            stage_restore(Path.home(), backup, ROOT)
        except subprocess.CalledProcessError as error:
            QMessageBox.critical(self, 'Restore not queued', (error.stderr or '').strip() or str(error))
            return False
        except (OSError, RuntimeError, ValueError) as error:
            QMessageBox.critical(self, 'Restore not queued', str(error))
            return False
        return True

    def nextId(self) -> int:
        return DONE


class ProfilePage(Page):
    def __init__(self) -> None:
        super().__init__('Device', 'Choose the profile that sets which app groups start selected.')
        self.group = QButtonGroup(self)
        for name, text in (('pc', 'PC: everyday, development, gaming, CAD/FPV'),
                           ('thinkpad', 'ThinkPad: everyday, development')):
            button = QRadioButton(text)
            button.setObjectName(name)
            self.group.addButton(button)
            self.box.addWidget(button)
        self.fish = QCheckBox('Make Fish my login shell')
        self.box.addSpacing(16)
        self.box.addWidget(self.fish)
        self.box.addStretch()

    def initializePage(self) -> None:
        wizard = self.wizard()
        next(b for b in self.group.buttons() if b.objectName() == wizard.profile).setChecked(True)
        self.fish.setChecked(wizard.fish)

    def validatePage(self) -> bool:
        wizard = self.wizard()
        button = self.group.checkedButton()
        assert button is not None
        wizard.profile = button.objectName()
        wizard.fish = self.fish.isChecked()
        return True


class ThemePage(Page):
    def __init__(self) -> None:
        super().__init__('Theme', 'Each theme sets the wallpaper and the Plasma, Kitty, Rofi, Fish, Starship and Fresh colours.')
        self.list = QListWidget()
        self.list.setViewMode(QListWidget.ViewMode.IconMode)
        self.list.setIconSize(QSize(192, 108))
        self.list.setSpacing(10)
        self.list.setUniformItemSizes(True)
        self.list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.list.setMovement(QListWidget.Movement.Static)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.box.addWidget(self.list)
        for theme_id, theme in THEMES.items():
            item = QListWidgetItem(f'{theme.faction}\n{theme.colors}')
            item.setData(Qt.ItemDataRole.UserRole, theme_id)
            item.setSizeHint(QSize(204, 150))
            item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter)
            self.list.addItem(item)
        self.loaded = False

    def load_thumbnails(self) -> None:
        for row in range(self.list.count()):
            item = self.list.item(row)
            assert item is not None
            try:
                path = wallpaper(item.data(Qt.ItemDataRole.UserRole))
            except FileNotFoundError:
                continue
            reader = QImageReader(str(path))
            size = reader.size()
            if size.isValid():
                reader.setScaledSize(size.scaled(QSize(192, 108), Qt.AspectRatioMode.KeepAspectRatio))
            image = reader.read()
            if not image.isNull():
                item.setIcon(QIcon(QPixmap.fromImage(image)))
            QApplication.processEvents()

    def initializePage(self) -> None:
        wizard = self.wizard()
        if wizard.theme_only:
            wizard.theme = current_theme(Path.home())
        theme_id = wizard.theme
        for row in range(self.list.count()):
            item = self.list.item(row)
            assert item is not None
            if item.data(Qt.ItemDataRole.UserRole) == theme_id:
                self.list.setCurrentRow(row)
        if not self.loaded:
            self.loaded = True
            QTimer.singleShot(0, self.load_thumbnails)

    def validatePage(self) -> bool:
        item = self.list.currentItem()
        assert item is not None
        theme_id = item.data(Qt.ItemDataRole.UserRole)
        self.wizard().theme = theme_id
        if self.wizard().theme_only:
            try:
                switch_theme(Path.home(), theme_id, ROOT / 'assets')
            except (OSError, ValueError) as error:
                QMessageBox.critical(self, 'Roost Theme', str(error))
                return False
        return True

    def nextId(self) -> int:
        return DONE if self.wizard().theme_only else APPS


class AppsPage(Page):
    def __init__(self) -> None:
        super().__init__('Apps', 'Core desktop tools are always installed. Tick the extras you want.')
        self.filter = QLineEdit()
        self.filter.setPlaceholderText('Filter applications…')
        self.filter.setAccessibleName('Filter applications')
        self.filter.setClearButtonEnabled(True)
        self.box.addWidget(self.filter)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(['Application', 'Installed from'])
        self.tree.setColumnWidth(0, 420)
        self.box.addWidget(self.tree)
        self.filter.textChanged.connect(self.filter_apps)
        self.note = QLabel()
        self.note.setWordWrap(True)
        self.box.addWidget(self.note)
        self.built_for: str | None = None

    def initializePage(self) -> None:
        wizard = self.wizard()
        if self.built_for == wizard.profile:
            return
        self.built_for = wizard.profile
        selected = expand(wizard.categories, wizard.defaults[wizard.profile])
        self.tree.clear()
        self.filter.clear()
        skipped = 0
        present = {app.category for app in wizard.apps.values()}
        for category in [name for name in [*wizard.categories, 'manual-setup'] if name in present and name != 'core']:
            parent = QTreeWidgetItem(self.tree, [category_name(category)])
            parent.setFlags(parent.flags() | Qt.ItemFlag.ItemIsAutoTristate | Qt.ItemFlag.ItemIsUserCheckable)
            for key in sorted(k for k, app in wizard.apps.items() if app.category == category):
                app: App = wizard.apps[key]
                channel = wizard.channels[key]
                child = QTreeWidgetItem(parent, [app.label, channel])
                child.setData(0, Qt.ItemDataRole.UserRole, key)
                child.setFlags(child.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                if channel == 'AUR':
                    skipped += 1
                    child.setFlags(child.flags() & ~Qt.ItemFlag.ItemIsEnabled)
                    child.setText(1, 'AUR (terminal only)')
                    child.setToolTip(0, 'AUR builds need PKGBUILD review at the yay diff prompt, so the GUI skips them.')
                    child.setCheckState(0, Qt.CheckState.Unchecked)
                else:
                    child.setCheckState(0, Qt.CheckState.Checked if key in selected else Qt.CheckState.Unchecked)
                if app.instructions:
                    child.setToolTip(0, app.instructions)
            if not any(child.flags() & Qt.ItemFlag.ItemIsEnabled for child in children(parent)):
                parent.setFlags(parent.flags() & ~Qt.ItemFlag.ItemIsEnabled)
        noun = '1 AUR app is' if skipped == 1 else f'{skipped} AUR apps are'
        pronoun = 'it' if skipped == 1 else 'them'
        self.note.setText(f'{noun} greyed out. Install {pronoun} later with yay, which shows each build '
                          'file for review.' if skipped else '')

    def groups(self) -> Iterator[QTreeWidgetItem]:
        root = self.tree.invisibleRootItem()
        assert root is not None
        return children(root)

    def filter_apps(self, text: str) -> None:
        query = text.strip().casefold()
        for group in self.groups():
            visible = False
            for child in children(group):
                matches = any(query in value.casefold() for value in
                              (child.text(0), child.data(0, Qt.ItemDataRole.UserRole), child.text(1)))
                child.setHidden(not matches)
                visible |= matches
            group.setHidden(not visible)
            if query and visible:
                group.setExpanded(True)

    def checked(self) -> set[str]:
        return {child.data(0, Qt.ItemDataRole.UserRole) for group in self.groups() for child in children(group)
                if child.checkState(0) == Qt.CheckState.Checked and child.flags() & Qt.ItemFlag.ItemIsEnabled}

    def validatePage(self) -> bool:
        self.wizard().selected = self.checked()
        return True


class ReviewPage(Page):
    def __init__(self) -> None:
        super().__init__('Review', 'Nothing has changed yet. Install asks for your password once.')
        self.text = QTextBrowser()
        self.box.addWidget(self.text)
        self.setCommitPage(True)
        self.setButtonText(QWizard.WizardButton.CommitButton, 'Install')

    def initializePage(self) -> None:
        wizard = self.wizard()
        plan = wizard.plan()

        def section(title: str, items: list[str]) -> str:
            return f'<h4>{title} ({len(items)})</h4><p>{", ".join(items) or "none"}</p>'

        manual = ''.join(f'<li><b>{label}.</b> {text}</li>' for label, text in plan.manual)
        metadata = {
            'arch': 'Pacman syncs package metadata and upgrades installed packages as part of the same transaction.',
            'debian': 'APT refreshes package metadata before installing the selection.',
            'fedora': 'DNF uses the enabled repositories and refreshes package metadata as needed.',
        }[wizard.host.family]
        self.text.setHtml(
            f'<p><b>Distro:</b> {wizard.host.distribution} &nbsp; <b>Device:</b> {wizard.profile} &nbsp; '
            f'<b>Theme:</b> {THEMES[wizard.theme].name} &nbsp; <b>Login shell:</b> '
            f'{"Fish" if wizard.fish else "unchanged"}</p>'
            + section('Native packages you chose', plan.native)
            + f'<p><i>{metadata} The package manager also installs any dependencies and proceeds after you '
              'choose Install.</i></p>'
            + section('User Flatpaks from Flathub', plan.flatpaks)
            + section('Verified pinned downloads', plan.assets)
            + (f'<h4>Manual setup afterwards</h4><ul>{manual}</ul>' if manual else '')
            + '<h4>What happens</h4><ol><li>Pinned downloads are checked against their SHA-256.</li>'
              '<li>A password prompt installs the native packages'
            + (' and sets Fish as your login shell' if wizard.fish else '') + '.</li>'
            '<li>Flatpaks install for your user only.</li><li>Settings are staged. Log out and back in to apply '
            'them before the panel starts, with a backup of every file they replace.</li></ol>')


class InstallPage(Page):
    def __init__(self) -> None:
        super().__init__('Installing', 'Keep this window open. You can keep using the computer.')
        self.label = QLabel('Starting…')
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setFont(QFont('monospace'))
        self.log.setMaximumBlockCount(5000)
        self.retry = QPushButton('Try again')
        self.retry.clicked.connect(self.start)
        self.retry.hide()
        for widget in (self.label, self.progress, self.log):
            self.box.addWidget(widget)
        self.box.addWidget(self.retry, alignment=Qt.AlignmentFlag.AlignLeft)
        self.process: QProcess | None = None
        self.finished_ok = False
        self.request: Path | None = None
        self.decoder = codecs.getincrementaldecoder('utf-8')('replace')
        self.partial_line = ''

    def running(self) -> bool:
        return self.process is not None and self.process.state() != QProcess.ProcessState.NotRunning

    def initializePage(self) -> None:
        self.start()

    def start(self) -> None:
        wizard = self.wizard()
        self.finished_ok = False
        wizard.button(QWizard.WizardButton.CancelButton).setEnabled(True)
        self.decoder.reset()
        self.partial_line = ''
        self.retry.hide()
        self.log.clear()
        self.progress.setRange(0, 0)
        self.label.setText('Starting…')
        with NamedTemporaryFile('w', prefix='roost-request-', suffix='.json', delete=False) as handle:
            json.dump({'profile': wizard.profile, 'theme': wizard.theme, 'apps': sorted(wizard.selected),
                       'fish': wizard.fish}, handle)
            self.request = Path(handle.name)
        process = QProcess(self)
        process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        process.readyReadStandardOutput.connect(self.read)
        process.finished.connect(self.done)
        process.errorOccurred.connect(self.failed_to_start)
        self.process = process
        process.start(sys.executable, ['-B', str(ROOT / 'scripts/gui_install.py'), str(self.request)])

    def read(self) -> None:
        assert self.process is not None
        self.feed_output(bytes(self.process.readAllStandardOutput().data()))

    def feed_output(self, chunk: bytes) -> None:
        lines = (self.partial_line + self.decoder.decode(chunk)).split('\n')
        self.partial_line = lines.pop()
        for line in lines:
            self.output_line(line)

    def flush_output(self) -> None:
        final = self.partial_line + self.decoder.decode(b'', final=True)
        self.partial_line = ''
        if final:
            self.output_line(final)

    def output_line(self, line: str) -> None:
        line = line.removesuffix('\r')
        if line.startswith('::step '):
            self.label.setText(f'<b>{line.removeprefix("::step ")}</b>')
        else:
            self.log.appendPlainText(line)

    def failed_to_start(self, error: QProcess.ProcessError) -> None:
        # FailedToStart never emits finished, so route it through the same cleanup and Try again path.
        if error == QProcess.ProcessError.FailedToStart:
            self.log.appendPlainText(f'Could not start the installer backend: {self.process.errorString() if self.process else error}')
            self.done(-1, QProcess.ExitStatus.CrashExit)

    def done(self, code: int, status: QProcess.ExitStatus) -> None:
        if self.process is not None:
            self.read()
        self.flush_output()
        if self.request:
            self.request.unlink(missing_ok=True)
        self.progress.setRange(0, 1)
        self.finished_ok = code == 0 and status == QProcess.ExitStatus.NormalExit
        self.progress.setValue(1 if self.finished_ok else 0)
        if self.finished_ok:
            self.label.setText('<b>Packages installed. Settings are ready for your next login.</b>')
        else:
            log = Path.home() / STATE / 'gui-install.log'
            log.parent.mkdir(parents=True, exist_ok=True)
            log.write_text(self.log.toPlainText())
            self.label.setText(f'<b style="color:#e05a5a">Install stopped (exit {code}). No desktop settings were '
                               f'changed.</b> The output below is saved to {log}.')
            self.retry.show()
        self.completeChanged.emit()
        if self.finished_ok:
            self.wizard().button(QWizard.WizardButton.CancelButton).setEnabled(False)

    def isComplete(self) -> bool:
        return self.finished_ok


class DonePage(Page):
    def __init__(self) -> None:
        super().__init__('Log out to finish', 'Your settings apply the next time you log in, before the panel starts.')
        self.message = QLabel()
        self.message.setWordWrap(True)
        self.logout_button = QPushButton('Log out now…')
        self.logout_button.clicked.connect(log_out)
        self.box.addWidget(self.message)
        self.box.addWidget(self.logout_button, alignment=Qt.AlignmentFlag.AlignLeft)
        self.box.addStretch()

    def initializePage(self) -> None:
        wizard = self.wizard()
        if wizard.theme_only:
            self.setTitle('Theme applied')
            self.setSubTitle(f'{THEMES[wizard.theme].name} is now active across your desktop.')
            self.message.setText(
                'Your wallpaper and Plasma, Kitty, Rofi, Fish, Starship, and Fresh colors have been updated '
                'immediately—no logout required. You can also launch "Roost Theme" or run `roost-theme <faction>` '
                'at any time.'
            )
            self.logout_button.hide()
        else:
            self.setTitle('Log out to finish')
            self.setSubTitle('Your settings apply the next time you log in, before the panel starts.')
            self.message.setText(
                'After you log back in, a message confirms the result. If the panel looks unfinished, the '
                f'details are in ~/{STATE}/first-login.log and ~/{STATE}/pending-apply.log.'
            )
            self.logout_button.show()


def main() -> None:
    migrate_state(Path.home())
    app = QApplication(sys.argv)
    app.setApplicationDisplayName('Roost Installer')
    app.setDesktopFileName('roost-installer')
    try:
        host = detect(Path('/etc/os-release'))
    except ValueError as error:
        QMessageBox.critical(None, 'Roost Installer', str(error))
        sys.exit(1)
    try:
        validate_host(host, host.family, offline=False)
        host_error = None
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
        host_error = str(error)
    wizard = Installer(host, host_error)
    wizard.show()
    sys.exit(app.exec())


if __name__ == '__main__':
    main()
