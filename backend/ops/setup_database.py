"""Initialize the production MySQL schema and prompt for the first scheduler."""

import os
import secrets
from getpass import getpass
from pathlib import Path


def main():
    if not os.getenv("DATABASE_URL"):
        os.environ["DATABASE_URL"] = getpass("MySQL SQLAlchemy URL (hidden): ").strip()
    if not os.environ["DATABASE_URL"].startswith("mysql+pymysql://"):
        raise SystemExit("Use a mysql+pymysql:// connection URL for the production database.")
    if not (os.getenv("DB_SSL_CA") or os.getenv("DB_SSL_CA_PEM")):
        ca = Path(input("Path to the MySQL CA PEM file: ").strip().strip('"')).expanduser()
        if not ca.is_file():
            raise SystemExit("The CA file was not found.")
        os.environ["DB_SSL_CA"] = str(ca.resolve())
    os.environ.setdefault("SECRET_KEY", secrets.token_urlsafe(32))

    from backend.app import app

    with app.app_context():
        app.cli.main(["init-db"], standalone_mode=False)
        app.cli.main(["create-admin"], standalone_mode=False)


if __name__ == "__main__":
    main()
