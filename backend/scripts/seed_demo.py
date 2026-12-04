"""Create the public demo account with the sample data (safe to run many times).

    python -m scripts.seed_demo            (inside the backend container / on the server)

Env: DEMO_EMAIL (default demo@insightbi.app), DEMO_PASSWORD (required, >= 8 chars).
The demo user is a MEMBER: visitors can ask questions and explore, but can't upload
or delete datasets, so the demo data stays intact.
"""

import os
import sys
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select

from app.core.security import hash_password
from app.db.session import SessionLocal
from app.models import Dataset, Membership, Organization, Role, User
from app.services.ingestion import ingest_file

SAMPLE_DIR = Path(__file__).resolve().parent.parent / "sample_data"
ORG_SLUG = "insightbi-demo"
ORG_NAME = "Addis Retail PLC (demo)"
DATASETS = [("sales.csv", "Sales 2025-2026"), ("products.xlsx", "products")]


def main() -> None:
    email = os.environ.get("DEMO_EMAIL", "demo@insightbi.app").lower()
    password = os.environ.get("DEMO_PASSWORD", "")
    if len(password) < 8:
        sys.exit("Set DEMO_PASSWORD (at least 8 characters)")

    db = SessionLocal()
    org = db.scalar(select(Organization).where(Organization.slug == ORG_SLUG))
    if org is None:
        org = Organization(name=ORG_NAME, slug=ORG_SLUG)
        db.add(org)
        db.flush()
        print(f"created organization {ORG_NAME}")

    user = db.scalar(select(User).where(User.email == email))
    if user is None:
        user = User(
            email=email,
            full_name="Demo Visitor",
            hashed_password=hash_password(password),
            email_verified_at=datetime.now(UTC),
        )
        db.add(user)
        db.flush()
        print(f"created demo user {email}")
    else:
        user.hashed_password = hash_password(password)  # keep the password in sync with the env

    membership = db.scalar(
        select(Membership).where(Membership.user_id == user.id, Membership.organization_id == org.id)
    )
    if membership is None:
        membership = Membership(user_id=user.id, organization_id=org.id, role=Role.member)
        db.add(membership)
    db.commit()

    existing = {
        d.source_filename
        for d in db.scalars(select(Dataset).where(Dataset.organization_id == org.id))
    }
    for filename, name in DATASETS:
        if filename in existing:
            print(f"dataset {filename} already loaded")
            continue
        content = (SAMPLE_DIR / filename).read_bytes()
        dataset = ingest_file(db, membership, filename, content, name)
        print(f"loaded {filename}: {dataset.row_count:,} rows -> {dataset.table_name}")
    print("demo ready")


if __name__ == "__main__":
    main()
