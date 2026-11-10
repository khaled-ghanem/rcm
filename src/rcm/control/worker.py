"""Control's maintenance process: the kernel's loop (heartbeat, encrypted backups, retention) plus Control's own alert
evaluation and notification outbox, passed in so the kernel imports no Control module (docs/ARCHITECTURE.md, "Layers").

Run as `python -m rcm.control.worker` (docker/products/control.yml).
"""

from __future__ import annotations

from rcm.control import models  # noqa: F401  (registers Control's tables before the schema is created)
from rcm.control.alerts import evaluate
from rcm.control.config import control_settings
from rcm.control.notifications import deliver
from rcm.platform.operations.worker import ControlHooks
from rcm.platform.operations.worker import main as kernel_main

HOOKS = ControlHooks(settings=control_settings, evaluate=evaluate, deliver=deliver)


def main() -> None:
    kernel_main(control=HOOKS)


if __name__ == "__main__":
    main()
