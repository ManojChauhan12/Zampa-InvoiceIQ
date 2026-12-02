
from collections import defaultdict
from decimal import Decimal as D
from .db import connect,audit
from . import ai,documents
from .rules import norm,financial,decide

class DocumentReadError(RuntimeError):
    """A safe explanation for an unreadable original document."""


def process(iid, correction=None):
    # Claim the job before calling external services. Never hold financial locks during AI calls.
    with connect() as c:
        row=c.execute('SELECT * FROM invoices WHERE id=%s FOR UPDATE',(iid,)).fetchone()
        if not row or row['status'] in ('PROCESSING','APPROVED','REJECTED'): raise ValueError('Invoice cannot be processed in its current state')
        c.execute("UPDATE invoices SET status='PROCESSING' WHERE id=%s",(iid,)); audit(c,iid,'PROCESSING','Job started')
    try:
        if correction:
            raise ValueError("Manual field overrides are disabled; upload a corrected source invoice")
        try:
            raw, images = documents.extract(row['path'])
        except Exception as exc:
            raise DocumentReadError('Unable to read the original document. Upload a readable PDF or image.') from exc
        inv = ai.extract_invoice(raw, images)
        confirmed = None
        with connect() as c:
            c.execute('UPDATE invoices SET raw_text=%s WHERE id=%s',(raw,iid)); audit(c,iid,'EXTRACTION','Document text and structured fields obtained')
            vendors=c.execute('SELECT * FROM vendors').fetchall()
            vendor=next((v for v in vendors if norm(v['name'])==norm(inv.vendor_name)),None)
        with connect() as c:
            # Serialize approvals for this vendor, then lock the selected PO.
            if vendor: vendor=c.execute('SELECT * FROM vendors WHERE id=%s FOR UPDATE',(vendor['id'],)).fetchone()
            rev=c.execute('''INSERT INTO revisions(invoice_id,number,vendor_name,invoice_date,po_reference,currency,subtotal,tax,total,tax_inclusive,ambiguous,confirmed_po,review_reason) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id''',(iid,inv.number,inv.vendor_name,inv.invoice_date,inv.po_reference,inv.currency,inv.subtotal,inv.tax,inv.total,inv.tax_inclusive,inv.ambiguous,confirmed,correction.reason if correction else None)).fetchone()['id']
            for x in inv.items: c.execute('INSERT INTO invoice_items(revision_id,description,quantity,unit_price,amount) VALUES (%s,%s,%s,%s,%s)',(rev,x.description,x.quantity,x.unit_price,x.amount))
            for e in inv.evidence: c.execute('INSERT INTO evidence(revision_id,field,page,source_text) VALUES (%s,%s,%s,%s)',(rev,e.field,e.page,e.source_text))
            results=[]
            def check(code,ok,reason,fail='REVIEW'): results.append((code,'PASS' if ok else fail,reason))
            required = {
                'invoice number': inv.number, 'vendor': inv.vendor_name,
                'invoice date': inv.invoice_date, 'currency': inv.currency, 'total': inv.total,
            }
            missing = [name for name, value in required.items() if value is None or value == '']
            identity_reason = 'Missing invoice fields: ' + ', '.join(missing) if missing else 'Required invoice fields are present.'
            check('R01', not missing, identity_reason, 'MISSING')
            check('R02',bool(vendor and vendor['approved']),'Vendor must be verified and approved')
            ref=(inv.po_reference or "").strip().upper()
            check('R03A',bool(ref),'PO number is mandatory','MISSING')
            check('R03B',bool(ref and any(e.field=='po_reference' and ref.casefold() in e.source_text.casefold() and norm(e.source_text) in norm(raw) for e in inv.evidence)),'PO reference must be supported by original document text')
            po=c.execute('SELECT * FROM purchase_orders WHERE id=%s FOR UPDATE',(ref,)).fetchone() if ref else None
            check('R03',bool(po and vendor and po['vendor_id']==vendor['id']),'PO vendor identity')
            check('R04',bool(po and po['active']),'Exact active PO required')
            currency_reason = (
                f'Invoice currency: {inv.currency or "missing"}; PO currency: {po["currency"]}.'
                if po else 'Currency comparison requires an exact purchase order.'
            )
            check('R06', bool(po and po['currency'] == inv.currency), currency_reason)
            exact=c.execute('''SELECT 1 FROM claims WHERE vendor_id=%s AND number=%s AND invoice_id<>%s''',(vendor['id'] if vendor else None,norm(inv.number),iid)).fetchone()
            same_file=c.execute("SELECT 1 FROM invoices WHERE sha=%s AND id<>%s AND status='APPROVED'",(row['sha'],iid)).fetchone()
            near=c.execute('''SELECT 1 FROM claims cl JOIN revisions r ON r.invoice_id=cl.invoice_id WHERE cl.vendor_id=%s AND r.total=%s AND r.invoice_date=%s AND cl.invoice_id<>%s''',(vendor['id'] if vendor else None,inv.total,inv.invoice_date,iid)).fetchone()
            check('R10',not(exact or same_file),'Confirmed duplicate identity or file','REJECT')
            if not(exact or same_file): check('R10B',not near,'Check for an approved invoice with the same vendor, date and total')
            critical={'number','vendor_name','invoice_date','currency','total','tax','subtotal'}
            grounded={e.field for e in inv.evidence if e.source_text.strip() and norm(e.source_text) in norm(raw)}
            check('R12',not inv.ambiguous and critical<=grounded,'Key fields must be supported by the invoice text')
            allocations=[]
            if po:
                lines=c.execute('SELECT * FROM po_items WHERE po_id=%s ORDER BY id FOR UPDATE',(po['id'],)).fetchall()
                tolerance=c.execute('SELECT tolerance FROM policies WHERE id=1').fetchone()['tolerance']
                rr,allocations=financial(inv,lines,tolerance); results.extend(rr)
                grouped=defaultdict(lambda:[D(0),D(0)])
                for pid,q,g,n in allocations: grouped[pid][0]+=q; grouped[pid][1]+=g
                for line in lines:
                    used=c.execute('SELECT COALESCE(sum(quantity),0) AS q FROM allocations WHERE po_item_id=%s',(line['id'],)).fetchone()['q']
                    check('R11',used+grouped[line['id']][0]<=line['quantity'],f"{line['id']}: used {used}, new {grouped[line['id']][0]}, limit {line['quantity']}")
                used=c.execute('SELECT COALESCE(sum(a.gross),0) AS g FROM allocations a JOIN po_items p ON p.id=a.po_item_id WHERE p.po_id=%s',(po['id'],)).fetchone()['g']
                check('R11B',inv.total is not None and used+inv.total<=po['ceiling'],f'Invoice total {inv.total}; previously approved {used}; PO limit {po["ceiling"]}.')
            status=decide(results)
            if status=='APPROVED':
                c.execute('INSERT INTO claims VALUES (%s,%s,%s)',(vendor['id'],norm(inv.number),iid))
                for pid,(q,g) in grouped.items():
                    if q: c.execute('INSERT INTO allocations VALUES (%s,%s,%s,%s)',(iid,pid,q,g))
            for r in results: c.execute('INSERT INTO validation_results(revision_id,rule,result,reason) VALUES (%s,%s,%s,%s)',(rev,*r))
            fallback='; '.join(r[2] for r in results if r[1]!='PASS') or 'All applicable rules passed.'
            c.execute('INSERT INTO decisions(revision_id,status,explanation) VALUES (%s,%s,%s)',(rev,status,fallback)); c.execute('UPDATE invoices SET status=%s WHERE id=%s',(status,iid)); audit(c,iid,'DECISION',status)
        return status
    except Exception as exc:
        message = (
            str(exc) if isinstance(exc, (DocumentReadError, ai.ExtractionError))
            else 'Invoice validation could not finish. Retry or check the backend logs.'
        )
        with connect() as c:
            c.execute("UPDATE invoices SET status='PROCESSING_FAILED' WHERE id=%s AND status='PROCESSING'", (iid,))
            audit(c, iid, 'ERROR', message)
        raise
