
import os
from pathlib import Path
import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / '.env')

def connect():
    url = os.getenv('DATABASE_URL')
    if not url:
        raise RuntimeError('Set DATABASE_URL in the project .env file')
    if conninfo_to_dict(url).get('dbname') not in ('invoice_db', 'invoicedb'):
        raise RuntimeError('InvoiceIQ must use invoice_db or invoicedb; check DATABASE_URL')
    return psycopg.connect(url, row_factory=dict_row, connect_timeout=5)

def audit(c, iid, stage, message):
    c.execute('INSERT INTO audit(invoice_id,stage,message) VALUES (%s,%s,%s)', (iid,stage,message))
