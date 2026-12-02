import os,uuid,hashlib,logging
from pathlib import Path
from fastapi import FastAPI,UploadFile,File,HTTPException
from fastapi.responses import FileResponse
from .db import connect,audit
from .ai import ExtractionError
from .workflow import DocumentReadError, process
from .schemas import Review
app=FastAPI(title='InvoiceIQ')
ROOT=Path(__file__).resolve().parents[1]/'storage'/'invoices'
@app.post('/api/invoices/upload')
def upload(file:UploadFile=File(...)):
    data=file.file.read(20*1024*1024+1)
    if len(data)>20*1024*1024: raise HTTPException(413,'File too large')
    ext='.pdf' if data.startswith(b'%PDF-') else '.png' if data.startswith(b'\x89PNG\r\n\x1a\n') else '.jpg' if data.startswith(b'\xff\xd8\xff') else None
    if not ext: raise HTTPException(400,'Unsupported file signature')
    iid = uuid.uuid4()
    path = ROOT / str(iid) / ('original' + ext)
    path.parent.mkdir(parents=True)
    path.write_bytes(data)
    with connect() as c:
        number = c.execute("SELECT nextval('invoice_display_id_seq') AS number").fetchone()['number']
        display = f'ID - {number:03d}'
        c.execute(
            'INSERT INTO invoices(id,display_id,path,sha) VALUES (%s,%s,%s,%s)',
            (iid, display, str(path), hashlib.sha256(data).hexdigest()),
        )
        audit(c, iid, 'RECEIVED', 'Original stored')
    return {'id':str(iid),'display_id':display}
def lookup(c,key):
    r=c.execute('SELECT * FROM invoices WHERE display_id=%s OR id::text=%s',(key,key)).fetchone()
    if not r and len(key) == 15 and key.startswith('IQ-'):
        r = c.execute(
            "SELECT * FROM invoices WHERE 'IQ-' || upper(left(replace(id::text, '-', ''), 12)) = %s",
            (key,),
        ).fetchone()
    if not r: raise HTTPException(404,'Invoice not found')
    return r
@app.get('/api/invoices')
def history():
    with connect() as c: return c.execute('SELECT i.id,i.display_id,i.status,i.created_at,r.number,r.vendor_name,r.total,r.currency FROM invoices i LEFT JOIN LATERAL (SELECT * FROM revisions WHERE invoice_id=i.id ORDER BY id DESC LIMIT 1) r ON true ORDER BY i.created_at DESC').fetchall()
@app.get('/api/invoices/{key}')
def detail(key:str):
    with connect() as c:
        i=lookup(c,key); r=c.execute('SELECT * FROM revisions WHERE invoice_id=%s ORDER BY id DESC LIMIT 1',(i['id'],)).fetchone(); out={'invoice':i,'revision':r,'audit':c.execute('SELECT stage,message,created_at FROM audit WHERE invoice_id=%s ORDER BY id',(i['id'],)).fetchall()}
        if r:
            for table in ('invoice_items','evidence','candidates','validation_results','decisions'): out[table]=c.execute(f'SELECT * FROM {table} WHERE revision_id=%s',(r['id'],)).fetchall()
        return out
@app.get('/api/invoices/{key}/document')
def original(key:str):
    with connect() as c: return FileResponse(lookup(c,key)['path'])
def run(key,review=None):
    with connect() as c: iid=lookup(c,key)['id']
    try: return {'status':process(iid,review)}
    except ValueError as e: raise HTTPException(409,str(e))
    except (ExtractionError, DocumentReadError) as exc:
        logging.warning('Invoice %s: %s', iid, exc)
        status_code = 502 if isinstance(exc, ExtractionError) else 422
        raise HTTPException(status_code, str(exc)) from exc
    except Exception:
        logging.exception('Validation failed for invoice %s', iid)
        raise HTTPException(500, 'Invoice validation could not finish. Retry or check the backend logs.')
@app.post('/api/invoices/{key}/process')
@app.post('/api/invoices/{key}/reprocess')
def start(key:str): return run(key)
@app.post('/api/invoices/{key}/review')
def review(key:str,body:Review): return run(key,body)
@app.get('/api/vendors')
def vendors():
    with connect() as c:return c.execute('SELECT * FROM vendors ORDER BY id').fetchall()
@app.get('/api/purchase-orders')
def orders():
    with connect() as c:return c.execute('SELECT p.*, v.name AS vendor_name FROM purchase_orders p JOIN vendors v ON v.id=p.vendor_id ORDER BY p.id').fetchall()
@app.get('/api/po-items')
def po_items():
    with connect() as c:return c.execute('SELECT * FROM po_items ORDER BY po_id,id').fetchall()
@app.post('/api/procurement/import')
def import_excel(file:UploadFile=File(...)):
    import pandas as pd
    from io import BytesIO
    try:
        sheets=pd.read_excel(BytesIO(file.file.read(5*1024*1024)),sheet_name=None,keep_default_na=False)
        with connect() as c:
            for table,cols in [('vendors',['id','name','approved']),('purchase_orders',['id','vendor_id','currency','ceiling','active']),('po_items',['id','po_id','description','quantity','price','tax_rate'])]:
                for row in sheets[table][cols].itertuples(index=False,name=None):
                    c.execute(f'INSERT INTO {table} ({",".join(cols)}) VALUES ({",".join(["%s"]*len(cols))})',tuple(str(x) for x in row))
        return {'message':'Imported new procurement records'}
    except Exception: raise HTTPException(400,'Invalid workbook or existing IDs; import rolled back')
