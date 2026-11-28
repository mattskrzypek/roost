#!/usr/bin/env python3
"""SUDO_ASKPASS helper: show a password dialog and print the answer for sudo. Exit 1 when cancelled."""
import shutil
import subprocess
import sys

prompt = sys.argv[1] if len(sys.argv) > 1 else 'Password:'
message = f'The Pigeon Installer needs administrator rights.\n\n{prompt}'
try:
    from PySide6.QtWidgets import QApplication, QInputDialog, QLineEdit
except ImportError:
    if not shutil.which('kdialog'):
        sys.exit(1)
    sys.exit(subprocess.run(['kdialog', '--title', 'Pigeon Installer', '--password', message], check=False).returncode)
app = QApplication([])
password, accepted = QInputDialog.getText(None, 'Pigeon Installer', message, QLineEdit.EchoMode.Password)
if not accepted:
    sys.exit(1)
print(password)
