import sys

command = sys.argv[1] if len(sys.argv) > 1 else "gui"
if command == "daemon":
    from .daemon import main
    main()
elif command == "restore":
    from .daemon import restore
    restore()
elif command == "undo-onboard":
    from .daemon import undo
    undo()
elif command == "gui":
    from .gui import main
    main()
else:
    raise SystemExit("usage: python3 -m g502 [gui|daemon|restore|undo-onboard]")
