# Entry point for frozen (PyInstaller) builds of AU2.
# Importing AU2.__main__ runs the application, exactly as `python -m AU2` does.
import warnings

# blessed (used by inquirer) warns about optional terminal capabilities that the bundled
# curses library doesn't know about (e.g. superscript). These are harmless, so keep startup clean.
warnings.filterwarnings("ignore", message="unknown terminal capability")

import AU2.__main__  # noqa: E402,F401
