"""InvoiceIQ dashboard and invoice review."""
import os
import re
from collections import Counter
from pathlib import Path
import httpx
import pandas as pd
import plotly.express as px
import streamlit as st
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[1] / '.env')
BASE = os.getenv('BACKEND_URL', 'http://127.0.0.1:8000').rstrip('/') + '/api'
st.set_page_config(page_title='InvoiceIQ', page_icon='📄', layout='wide')
st.markdown('<style>' + Path(__file__).with_name('style.css').read_text() + '</style>', unsafe_allow_html=True)


class APIError(RuntimeError):
    def __init__(self, response):
        self.status_code = response.status_code
        try:
            payload = response.json()
        except ValueError:
            payload = None
        detail = payload.get('detail') if isinstance(payload, dict) else None
        super().__init__(detail if isinstance(detail, str) else f'Request failed (HTTP {self.status_code}).')


def api(method, path, **kwargs):
    response = httpx.request(method, BASE + path, timeout=300, **kwargs)
    if response.is_error:
        raise APIError(response)
    return response.json()


def table(rows, columns=None):
    if not rows:
        st.caption('No records available.')
        return
    frame = pd.DataFrame(rows)
    if columns:
        frame = frame.reindex(columns=columns)
    st.dataframe(frame, hide_index=True, use_container_width=True)


EVIDENCE_FIELDS = {
    'number': 'Invoice number',
    'vendor_name': 'Vendor',
    'invoice_date': 'Invoice date',
    'po_reference': 'Purchase order',
    'currency': 'Currency',
    'subtotal': 'Subtotal',
    'tax': 'Tax',
    'total': 'Total',
}

PO_CHECKS = {
    'R03': 'Vendor match',
    'R04': 'Active purchase order',
    'R06': 'Currency match',
    'R07': 'Tax and totals',
    'R08': 'Line price',
    'R09': 'Line match',
    'R11': 'Quantity limit',
    'R11B': 'Spending limit',
}

DECISION_REASONS = {
    'APPROVED': 'Approved because all recorded validation checks passed.',
    'REJECTED': 'Rejected because a check found a confirmed duplicate invoice.',
    'MANUAL_REVIEW': 'Needs review because one or more checks could not verify the invoice automatically.',
    'INFORMATION_REQUIRED': 'Missing information required for automatic validation.',
}


def evidence_rows(revision, evidence, raw):
    parts = re.split(r'^PAGE ([0-9]+):[ \t]*$', raw, flags=re.MULTILINE)
    pages = {
        int(parts[index]): ' '.join(parts[index + 1].casefold().split())
        for index in range(1, len(parts), 2)
    }
    fields = dict.fromkeys([*EVIDENCE_FIELDS, *(entry['field'] for entry in evidence)])
    by_field = {}
    for entry in evidence:
        by_field.setdefault(entry['field'], []).append(entry)
    for field in fields:
        value = (revision or {}).get(field)
        for entry in by_field.get(field, [{}]):
            page = entry.get('page')
            quote = entry.get('source_text') or ''
            normalized = ' '.join(quote.casefold().split())
            if not normalized:
                result = 'No source quote recorded'
            elif not pages.get(page):
                result = 'Page text unavailable'
            elif normalized in pages[page]:
                result = 'Quote found on page'
            else:
                result = 'Quote not found on page'
            yield {
                'Field': EVIDENCE_FIELDS.get(field, field),
                'Extracted value': '—' if value is None else str(value),
                'Page': page,
                'Source text': quote,
                'Evidence': result,
            }


def flow(key):
    detail = api('GET', '/invoices/' + key)
    invoice = detail['invoice']
    revision = detail.get('revision')
    status = invoice['status']

    st.subheader(key)
    status_messages = {
        'APPROVED': (st.success, 'Approved'),
        'REJECTED': (st.error, 'Rejected'),
        'PROCESSING_FAILED': (st.error, 'Processing failed. Retry this saved invoice.'),
        'MANUAL_REVIEW': (st.warning, 'Needs review'),
        'INFORMATION_REQUIRED': (st.warning, 'Missing information'),
        'PROCESSING': (st.info, 'Processing'),
        'RECEIVED': (st.info, 'Ready to process'),
    }
    display, message = status_messages.get(status, (st.info, status.replace('_', ' ').title()))
    if status == 'PROCESSING_FAILED':
        last_error = next((entry['message'] for entry in reversed(detail.get('audit', []))
                           if entry['stage'] == 'ERROR'), None)
        if last_error:
            message = last_error
    display(message)

    rules = detail.get('validation_results', [])
    if status in ('RECEIVED', 'PROCESSING_FAILED', 'MANUAL_REVIEW', 'INFORMATION_REQUIRED'):
        label = 'Process invoice' if status == 'RECEIVED' else 'Retry processing'
        if st.button(label, key='retry-' + key):
            try:
                with st.spinner('Extracting and validating the invoice…'):
                    api('POST', '/invoices/' + key + '/process')
            except RuntimeError as exc:
                st.error(str(exc))
            else:
                st.rerun()

    summary, checks, source = st.tabs(['Invoice details', 'All checks', 'Source and history'])
    with summary:
        if revision:
            table([revision], ['number', 'vendor_name', 'invoice_date', 'po_reference',
                               'currency', 'subtotal', 'tax', 'total'])
            st.markdown('**Line items**')
            table(detail.get('invoice_items'), ['description', 'quantity', 'unit_price', 'amount'])
        else:
            st.caption('Extracted invoice details will appear after processing.')
    with checks:
        table(rules, ['result', 'reason', 'rule'])
    with source:
        if st.button('Load original document', key='load-' + key):
            doc = httpx.get(BASE + '/invoices/' + key + '/document', timeout=30)
            if doc.is_success:
                suffix = '.pdf' if doc.content.startswith(b'%PDF') else '.png' if doc.content.startswith(b'\x89PNG') else '.jpg'
                st.download_button('Download original', doc.content, file_name=key + suffix, key='doc-' + key)
            else:
                st.warning('Original document unavailable.')
        with st.expander('Extracted text and field evidence'):
            raw = invoice.get('raw_text') or ''
            st.text(raw or 'No extracted text available.')
            if revision or detail.get('evidence'):
                st.caption('Evidence checks whether the source quote appears on the cited page.')
                table(list(evidence_rows(revision, detail.get('evidence', []), raw)))
        with st.expander('Processing history'):
            table(detail.get('audit'), ['stage', 'message', 'created_at'])

    if status in DECISION_REASONS:
        st.subheader('Final comparison and reasoning')
        po_rows = [
            {'Check': PO_CHECKS[rule['rule']], 'Result': rule['result'], 'Comparison': rule['reason']}
            for rule in rules if rule['rule'] in PO_CHECKS
        ]
        if po_rows:
            ref = (revision or {}).get('po_reference')
            st.caption(f'Recorded PO checks for {ref}.' if ref else 'Recorded purchase-order checks.')
            table(po_rows)
        st.write(DECISION_REASONS[status])
        for rule in rules:
            if rule['result'] != 'PASS':
                st.text(f"• {rule['reason']}")


def dashboard(rows):
    st.title('Invoice overview')
    st.caption('Monitor invoice decisions and processing activity.')
    counts = Counter(r['status'] for r in rows)
    total = len(rows)
    approved, rejected = counts['APPROVED'], counts['REJECTED']
    attention = total-approved-rejected
    for col, label, value in zip(st.columns(4), ['Total invoices','Approved','Needs attention','Rejected'], [total,approved,attention,rejected]):
        col.metric(label,value)
    left,right = st.columns([3,2])
    with left:
        st.subheader('Invoice status distribution')
        if total:
            frame = pd.DataFrame({'Status':['Approved','Needs attention / pending','Rejected'],'Invoices':[approved,attention,rejected]})
            fig = px.pie(
                frame, names='Status', values='Invoices', hole=.66, color='Status',
                color_discrete_map={
                    'Approved': '#167447',
                    'Needs attention / pending': '#a15b08',
                    'Rejected': '#b8394b',
                },
                template='plotly_white',
            )
            fig.update_traces(
                marker=dict(line=dict(color='#ffffff', width=2)),
                textinfo='percent',
                textposition='inside',
                insidetextfont=dict(color='#ffffff'),
            )
            fig.update_layout(
                margin=dict(t=12, b=12, l=8, r=8),
                height=320,
                font=dict(color='#17233c'),
                legend=dict(orientation='h', x=.5, xanchor='center', y=-.06),
                annotations=[dict(text=str(total), x=.5, y=.5, font_size=28, showarrow=False)],
                uniformtext=dict(minsize=11, mode='hide'),
            )
            st.plotly_chart(fig, use_container_width=True, theme=None)
        else:
            st.info('Upload an invoice to populate the chart.')
    with right:
        st.subheader('Processing summary')
        st.metric('Approval rate', f'{approved/total:.1%}' if total else '—')
        table([{'Status':k.replace('_',' ').title(),'Invoices':v} for k,v in counts.items()])
    st.subheader('Recent activity')
    table(rows[:10], ['display_id','vendor_name','number','total','currency','status','created_at'])


st.sidebar.title('InvoiceIQ')
st.sidebar.caption('Intelligent invoice automation')
page = st.sidebar.radio('Workspace',['Dashboard','Process Invoice','Invoice History','AI Exceptions','Procurement'],label_visibility='collapsed')
try:
    if page == 'Dashboard':
        dashboard(api('GET','/invoices'))
    elif page == 'Process Invoice':
        st.title('Process invoice')
        f = st.file_uploader('Upload PDF or image (maximum 20 MB)',type=['pdf','png','jpg','jpeg'])
        if st.button('Validate invoice', type='primary', disabled=f is None):
            if f.size > 20*1024*1024:
                st.error('File exceeds 20 MB.')
            else:
                with st.status('Processing invoice…',expanded=True) as progress:
                    st.write('Saving original document')
                    record = api('POST','/invoices/upload',files={'file':(f.name,f.getvalue(),f.type)})
                    st.session_state['last_invoice'] = record['display_id']
                    st.write('Running AI extraction, PO matching and validation')
                    try:
                        api('POST', '/invoices/' + record['id'] + '/process')
                    except RuntimeError as exc:
                        progress.update(label=str(exc), state='error', expanded=False)
                    else:
                        progress.update(label='Validation complete', state='complete', expanded=False)
        if st.session_state.get('last_invoice'):
            try:
                flow(st.session_state['last_invoice'])
            except APIError as exc:
                if exc.status_code != 404:
                    raise
                del st.session_state['last_invoice']
    elif page == 'Procurement':
        st.title('Procurement')
        st.subheader('Vendors')
        table(api('GET','/vendors'))
        st.subheader('Purchase orders')
        table(api('GET','/purchase-orders'))
        st.subheader('Purchase order line items')
        table(api('GET','/po-items'))
        f = st.file_uploader('Import procurement workbook',type=['xlsx'])
        if f and st.button('Import workbook'):
            st.success(api('POST','/procurement/import',files={'file':(f.name,f.getvalue())})['message'])
    else:
        st.title(page)
        rows = api('GET','/invoices')
        if page == 'AI Exceptions':
            rows = [r for r in rows if r['status'] in ('MANUAL_REVIEW','INFORMATION_REQUIRED','PROCESSING_FAILED','RECEIVED')]
            st.caption('Investigate flagged checks and retry only when appropriate.')
        q = st.text_input('Search by invoice ID, vendor or invoice number').lower()
        rows = [r for r in rows if q in str(r).lower()]
        table(rows,['display_id','vendor_name','number','total','currency','status','created_at'])
        if rows:
            key = st.selectbox('Open processing flow', [None]+[r['display_id'] for r in rows],format_func=lambda x:x or 'Select invoice')
            if key:
                flow(key)
except httpx.RequestError:
    st.error('Cannot reach the backend. Check FastAPI and BACKEND_URL.')
except Exception as exc:
    st.error(str(exc))
    st.caption('If upload succeeded, the invoice is saved. Open AI Exceptions to inspect or retry it.')
