"""Run DOM integration tests against admin_preview without putting its password in argv."""

import subprocess
from getpass import getpass

if __name__ == "__main__":
    password = getpass("Disposable preview password: ")
    result = subprocess.run(
        ["node", "--experimental-vm-modules", "tests/admin_ui.mjs"],
        input=password,
        text=True,
    )
    raise SystemExit(result.returncode)
