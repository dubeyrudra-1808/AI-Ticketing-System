"""python -m app.cli create-admin --email E --username U | reset-password --email E | seed-demo [--reset]"""

import argparse
import asyncio
import getpass
import os

from pydantic import ValidationError

from app.models.database import close_mongo_connection, connect_to_mongo, get_database
from app.models.user import UserCreate, UserRole
from app.services.auth_service import DuplicateUser, auth_service
from app.services.demo_service import seed_demo


def ask_password() -> str:
    return os.environ.get("ADMIN_PASSWORD") or getpass.getpass("Password (8 characters or more): ")


async def reset_password(email: str) -> str:
    """The way back in when email is not set up, or the only admin forgot the password."""
    user = await auth_service.get_user_by_email(email)
    if user is None:
        raise SystemExit("No account has this email.")
    password = ask_password()
    if not 8 <= len(password) <= 128:
        raise SystemExit("The password must have 8 to 128 characters.")
    await auth_service.set_password(user, password)
    return f"New password set for {user.email}. Their old sessions have ended."


async def create_admin(email: str, username: str) -> str:
    """Create an admin, or promote and reactivate the account that already has this email."""
    existing = await auth_service.get_user_by_email(email)
    if existing:
        await auth_service.update_user(existing.id, {"role": UserRole.ADMIN, "is_active": True})
        return f"{existing.email} is now an admin. The password was not changed."
    password = ask_password()
    try:
        user = await auth_service.create_user(
            UserCreate(email=email, username=username, password=password), UserRole.ADMIN
        )
    except ValidationError as exc:  # its own text would print the password
        raise SystemExit("\n".join(f"{error['loc'][0]}: {error['msg']}" for error in exc.errors())) from None
    except DuplicateUser as exc:
        raise SystemExit(str(exc)) from None
    return f"Created admin {user.email}."


async def run(args: argparse.Namespace) -> None:
    try:
        await connect_to_mongo()
        if args.command == "create-admin":
            print(await create_admin(args.email, args.username))
        elif args.command == "reset-password":
            print(await reset_password(args.email))
        else:
            try:
                await seed_demo(get_database(), reset=args.reset)
            except RuntimeError as exc:
                raise SystemExit(str(exc)) from None
            print("Demo data is ready.")
    finally:
        await close_mongo_connection()


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    admin = commands.add_parser("create-admin", help="create an admin, or promote an existing user")
    admin.add_argument("--email", required=True)
    admin.add_argument("--username", required=True)
    forgotten = commands.add_parser("reset-password", help="set a new password for an account")
    forgotten.add_argument("--email", required=True)
    seed = commands.add_parser("seed-demo", help="fill the database with invented tickets")
    seed.add_argument(
        "--reset", action="store_true", help="delete the old demo data first (only documents marked demo)"
    )
    asyncio.run(run(parser.parse_args()))


if __name__ == "__main__":
    main()
