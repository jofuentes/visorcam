"""Punto de entrada del ejecutable (PyInstaller no admite `-m visorcam`)."""

import sys

from visorcam.__main__ import main

sys.exit(main())
