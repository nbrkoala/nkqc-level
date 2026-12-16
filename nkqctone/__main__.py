import sys

from .cli import main

if len(sys.argv) == 1:
    from .gui import main as gui_main

    raise SystemExit(gui_main())

raise SystemExit(main())
