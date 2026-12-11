"""Start the optional Skill manager on the local machine."""

import argparse
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description="Run the local MiniAgent Skill manager")
    parser.add_argument("-C", "--workspace", type=Path, default=Path.cwd())
    parser.add_argument("--port", type=int, default=8766)
    args = parser.parse_args()
    if not args.workspace.is_dir():
        parser.error("workspace must be an existing directory")

    import uvicorn

    from .server import create_app

    uvicorn.run(create_app(args.workspace), host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
