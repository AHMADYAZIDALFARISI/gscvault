"""Jalankan sebagai: python -m gscvault ..."""

import sys

from .cli import entry

if __name__ == "__main__":
    sys.exit(entry())
