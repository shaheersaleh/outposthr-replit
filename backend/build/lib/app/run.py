import asyncio
import os
import selectors
import sys

import uvicorn


def selector_loop_factory(use_subprocess: bool = False):
    """Use the event loop required by psycopg's async pool on Windows."""
    del use_subprocess
    return asyncio.SelectorEventLoop(selectors.SelectSelector())


def main() -> None:
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

    config = uvicorn.Config(
        "app.main:app",
        host=os.getenv("API_HOST", "127.0.0.1"),
        port=int(os.getenv("PORT", os.getenv("API_PORT", "4000"))),
        loop="asyncio",
        reload=False,
    )
    server = uvicorn.Server(config)
    if sys.platform == "win32":
        asyncio.run(
            server.serve(),
            loop_factory=lambda: selector_loop_factory(),
        )
    else:
        server.run()


if __name__ == "__main__":
    main()
