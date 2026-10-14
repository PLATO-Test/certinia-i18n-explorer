"""`python -m i18n_explorer`: how .mcp.json starts the server.

Not a console-script launcher: on Windows a running `.exe` in the environment cannot be replaced,
so an update of the shared environment would fail while another session runs the server.
"""

from .server import main

if __name__ == "__main__":
    main()
