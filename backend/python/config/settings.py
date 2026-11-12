import os

# Loopback by default, so patient data is not served to the network. Containers set PERSEPHONE_SCR_HOST=0.0.0.0.
HOST = os.getenv("PERSEPHONE_SCR_HOST", "127.0.0.1")
PORT = int(os.getenv("PERSEPHONE_SCR_PORT", "5000"))
VERSION = "1.0"
RUNTIME = "Scientific Compute Runtime (SCR)"
DEBUG = os.getenv("PERSEPHONE_DEBUG", "0") == "1"
# Largest request body accepted, in bytes. A patient record is a few kilobytes.
MAX_BODY_BYTES = int(os.getenv("PERSEPHONE_MAX_BODY_BYTES", str(2 * 1024 * 1024)))
# The dashboard is served by the gateway on the same origin, so browsers need no wider access than this.
ALLOWED_ORIGIN = os.getenv("PERSEPHONE_ALLOWED_ORIGIN", "http://localhost:3000")
