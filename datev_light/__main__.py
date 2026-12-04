"""Start: python -m datev_light  →  http://127.0.0.1:8000"""

import os
import threading
import webbrowser

import uvicorn

from .app import create_app


def main() -> None:
    port = int(os.environ.get("PORT", "8000"))
    if not os.environ.get("KEIN_BROWSER"):
        threading.Timer(1.2, webbrowser.open, args=[f"http://127.0.0.1:{port}"]).start()
    uvicorn.run(create_app(), host="127.0.0.1", port=port)


if __name__ == "__main__":
    main()
