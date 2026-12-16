"""Atalho para abrir a GUI sem console (duplo clique no Windows)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from nkqctone.gui import main  # noqa: E402

raise SystemExit(main())
