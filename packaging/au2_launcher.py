# Entry point for frozen (PyInstaller) builds of AU2.
# Importing AU2.__main__ runs the application, exactly as `python -m AU2` does.
import os
import sys

# The bundled OpenSSL looks for CA certificates where they were on the build machine, which may not
# exist on the user's machine, so HTTPS (e.g. importing players from Google Sheets) would fail.
# Point it at certifi's bundle instead, unless the user has configured their own.
if getattr(sys, "frozen", False) and "SSL_CERT_FILE" not in os.environ:
    import certifi
    os.environ["SSL_CERT_FILE"] = certifi.where()

import AU2.__main__  # noqa: E402,F401
