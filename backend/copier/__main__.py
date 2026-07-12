"""Daemon entrypoint: `python -m backend.copier` (from the repo root, in the
desktop session — the terminals need interactive Windows)."""
import logging

from .supervisor import main

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s [%(name)s] %(message)s")
    main()
