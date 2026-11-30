"""`python -m certinia_i18n_explorer`: how .mcp.json starts the server.

Not a console-script launcher: on Windows a running `.exe` in the environment cannot be replaced,
so an update of the shared environment would fail while another session runs the server.
"""

from . import startup

startup.mark(startup.STARTING)  # before the server's imports, which take most of its start

from .server import main  # noqa: E402

if __name__ == "__main__":
    main()
