"""Start the web UI and API:  python -m repair_agent.server  (then open http://127.0.0.1:8000)."""

import argparse
from pathlib import Path

from dotenv import load_dotenv


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--host", default="127.0.0.1", help="Keep localhost unless you know why")
    parser.add_argument("--reload", action="store_true", help="Restart on code changes")
    args = parser.parse_args()
    # Keys stay in the server process. The browser never receives them.
    load_dotenv(Path(".env"), override=False, interpolate=False)
    import uvicorn

    uvicorn.run("repair_agent.api:app", host=args.host, port=args.port, reload=args.reload)


if __name__ == "__main__":
    main()
