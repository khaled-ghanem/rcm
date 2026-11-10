"""Control's backup command: the kernel's (create | restore | record-verification) with Control's own database
settings passed in. Run as `python -m rcm.control.backups ...`."""

from __future__ import annotations

from rcm.control import models  # noqa: F401  (registers Control's tables before the schema is created)
from rcm.control.config import control_settings
from rcm.platform.operations.backups import main as kernel_main


def main() -> int:
    return kernel_main(control_settings=control_settings)


if __name__ == "__main__":
    raise SystemExit(main())
