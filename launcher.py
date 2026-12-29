#!/usr/bin/env python3
# Copyright the Redoubt contributors.
# SPDX-License-Identifier: AGPL-3.0-only

import os
import sys

# Forza UTF-8 per l'I/O standard su Windows per evitare problemi con i font e i caratteri speciali
# (prima di importare l'applicazione: altrimenti i flussi sono già stati inizializzati)
if sys.platform == "win32":
    os.environ["PYTHONIOENCODING"] = "utf-8"
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")
    if hasattr(sys.stdin, "reconfigure"):
        try:
            sys.stdin.reconfigure(encoding="utf-8")
        except (OSError, ValueError):
            pass

from redoubt.app import main

if __name__ == "__main__":
    sys.exit(main())
