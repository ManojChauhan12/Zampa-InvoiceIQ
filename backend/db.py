
import os
from pathlib import Path

import psycopg
from psycopg.rows import dict_row
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]

load_dotenv(ROOT / ".env")


def connect():
    url = os.getenv("DATABASE_URL")

    if not url:
        raise RuntimeError(
            "DATABASE_URL environment variable is not configured"
        )

    return psycopg.connect(
        url,
        row_factory=dict_row,
        connect_timeout=10
    )


def audit(c, iid, stage, message):
    c.execute(
        """
        INSERT INTO audit(invoice_id, stage, message)
        VALUES (%s, %s, %s)
        """,
        (iid, stage, message)
    )
