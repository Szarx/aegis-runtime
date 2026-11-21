"""Explicit migration and local server commands."""

import argparse
import os

from .api import create_app
from . import maintenance_cli
from .storage import PostgresSpanStore
from .storage.postgres import SCHEMA_VERSIONS


def configured_store() -> PostgresSpanStore:
    return PostgresSpanStore(os.environ.get("AEGIS_DATABASE_URL", ""), os.environ.get("AEGIS_DB_SCHEMA", "aegis"))


def configured_app(store):
    return create_app(store, api_token=os.environ.get("AEGIS_API_TOKEN") or None,
                      approval_request_token=os.environ.get("AEGIS_APPROVAL_REQUEST_TOKEN") or None,
                      approval_review_token=os.environ.get("AEGIS_APPROVAL_REVIEW_TOKEN") or None,
                      approval_reviewer=os.environ.get("AEGIS_APPROVAL_REVIEWER", "local-reviewer"),
                      approval_execution_token=os.environ.get("AEGIS_APPROVAL_EXECUTION_TOKEN") or None,
                      approval_executor=os.environ.get("AEGIS_APPROVAL_EXECUTOR", "local-executor"))


def main():
    parser = argparse.ArgumentParser(description="Aegis Collector")
    subcommands = parser.add_subparsers(dest="command", required=True)
    subcommands.add_parser("migrate")
    server = subcommands.add_parser("serve")
    server.add_argument("--host", default="127.0.0.1")
    server.add_argument("--port", type=int, default=8000)
    server.add_argument("--migrate", action="store_true")
    maintenance_cli.add_commands(subcommands)
    args = parser.parse_args()
    if args.command == "maintenance":
        return maintenance_cli.execute(args, configured_store, configured_app)
    store = configured_store()
    if args.command == "migrate" or args.migrate:
        store.migrate()
    if args.command == "migrate":
        print(f"Aegis schema version {SCHEMA_VERSIONS[-1]} is ready")
        return
    import uvicorn
    uvicorn.run(configured_app(store), host=args.host, port=args.port)


if __name__ == "__main__":
    raise SystemExit(main())
