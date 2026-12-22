"""Safe local setup, demo ingestion and automated folder-based ETL."""

import argparse
import getpass
import secrets
from pathlib import Path

from dec.core.config import Settings
from dec.core.security import create_user, reset_password
from dec.ingestion import SUPPORTED
from dec.repositories.store import Store
from dec.services.service import Service


def main():
    parser = argparse.ArgumentParser(description="DEC — Data Engineering Copilot command line")
    sub = parser.add_subparsers(dest="cmd", required=True)
    u = sub.add_parser("create-user")
    u.add_argument("username")
    sub.add_parser("reset-password").add_argument("username")
    rebate = sub.add_parser("rebate")
    rebate.add_argument("username")
    rebate.add_argument(
        "--phase3", action="store_true", help="Create a separate enhanced synthetic workspace"
    )
    d = sub.add_parser("demo")
    d.add_argument("--samples", default="samples")
    i = sub.add_parser("ingest-folder")
    i.add_argument("--project", required=True)
    i.add_argument("--user", required=True)
    i.add_argument("--directory", required=True)
    i.add_argument("--revision", default="1")
    args = parser.parse_args()
    settings = Settings.from_env()
    db = Store(settings.database)
    db.initialize()
    svc = Service(db, settings)
    if args.cmd == "rebate":
        from dec.services.rebate import seed

        print(seed(svc, args.username, phase3=args.phase3))
        return
    if args.cmd in ("create-user", "reset-password"):
        pw = getpass.getpass(
            f"New password ({settings.password_min}-{settings.password_max}, letter and digit): "
        )
        if pw != getpass.getpass("Confirm: "):
            raise SystemExit("Passwords do not match")
        try:
            (create_user if args.cmd == "create-user" else reset_password)(
                db, args.username, pw, settings
            )
        except ValueError as exc:
            raise SystemExit(str(exc))
        print("Account updated")
        return
    if args.cmd == "demo":
        if db.one("SELECT id FROM users WHERE name IN ('demo_engineer','demo_reviewer')"):
            raise SystemExit("Existing demo detected. Use existing accounts.")
        users = []
        for name in ("demo_engineer", "demo_reviewer"):
            existing = db.one("SELECT id FROM users WHERE name=?", (name,))
            if existing:
                raise SystemExit(
                    "Demo accounts already exist; use existing credentials or initialize a new database"
                )
            password = (
                "Aa1!"
                + secrets.token_urlsafe(100)[
                    : min(settings.password_max, max(20, settings.password_min)) - 4
                ]
            )
            u = create_user(db, name, password)
            users.append(u)
            print(f"{name}: {password}")
        p = svc.create_project(users[0], "Retail Data Migration · Demo")
        svc.grant(users[0], p, "demo_reviewer", "reviewer")
        for path in sorted(Path(args.samples).iterdir()):
            if path.is_file() and path.suffix.lower() in SUPPORTED:
                svc.ingest(users[0], p, path.name, path.read_bytes(), "demo")
        print("Demo project:", p)
        print("Store these generated passwords securely.")
        return
    user = db.one("SELECT id FROM users WHERE name=?", (args.user.lower(),))
    if not user:
        raise SystemExit("User not found")
    # Run only as a trusted operator with access to database credentials.
    root = Path(args.directory)
    if not root.is_dir():
        raise SystemExit("Input directory missing")
    count = 0
    failed = 0
    for path in sorted(root.iterdir()):
        if not path.is_file() or path.is_symlink() or path.suffix.lower() not in SUPPORTED:
            continue
        if path.stat().st_size > settings.max_upload:
            print("Skipped oversized:", path.name)
            failed += 1
            continue
        try:
            result = svc.ingest(
                user["id"],
                args.project,
                path.name,
                path.read_bytes(),
                args.revision,
                source="WORKSPACE_FOLDER",
            )
            if result["status"] == "failed":
                failed += 1
                print(path.name, "parse failed")
                continue
            print(path.name, "duplicate" if result["duplicate"] else "indexed")
            count += 1
        except Exception as e:  # noqa: BLE001 - continue importing independent files
            print(path.name, "failed", type(e).__name__)
            failed += 1
    print(f"ETL complete: {count} success/duplicate, {failed} failed")
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
