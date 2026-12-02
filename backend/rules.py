"""Deterministic invoice totals, PO line matching, and decision precedence."""
from decimal import Decimal

CENT = Decimal('0.01')


def close(actual, expected):
    return abs(actual - expected) <= CENT


def norm(text):
    return ' '.join((text or '').casefold().split())


def decide(results):
    results_by_status = {result for _, result, _ in results}
    for flag, status in (
        ('REJECT', 'REJECTED'),
        ('MISSING', 'INFORMATION_REQUIRED'),
        ('REVIEW', 'MANUAL_REVIEW'),
    ):
        if flag in results_by_status:
            return status
    return 'APPROVED'


def financial(invoice, lines, tolerance):
    amounts = (invoice.subtotal, invoice.tax, invoice.total, invoice.tax_inclusive)
    if (
        None in amounts
        or not invoice.items
        or any(None in (item.quantity, item.unit_price, item.amount) for item in invoice.items)
    ):
        return [('R05', 'MISSING', 'Add the missing totals, tax details or line amounts.')], []

    results = []
    allocations = []

    def check(code, passed, reason):
        results.append((code, 'PASS' if passed else 'REVIEW', reason))

    line_total = invoice.total if invoice.tax_inclusive else invoice.subtotal
    check(
        'R05',
        all(
            item.quantity > 0
            and item.unit_price >= 0
            and item.amount >= 0
            and close(item.quantity * item.unit_price, item.amount)
            for item in invoice.items
        )
        and min(invoice.subtotal, invoice.tax, invoice.total) >= 0
        and close(invoice.subtotal + invoice.tax, invoice.total)
        and close(sum(item.amount for item in invoice.items), line_total),
        'Invoice line amounts, subtotal, tax and total must add up.',
    )

    for item in invoice.items:
        matches = [line for line in lines if norm(line['description']) == norm(item.description)]
        if len(matches) != 1:
            check('R09', False, f'{item.description} needs exactly one matching PO line.')
            continue
        line = matches[0]
        tax_multiplier = 1 + line['tax_rate'] / 100
        net = item.amount / tax_multiplier if invoice.tax_inclusive else item.amount
        expected = item.quantity * line['price']
        allowed_difference = expected * tolerance / 100 if expected else CENT
        check(
            'R08',
            abs(net - expected) <= allowed_difference,
            f'{item.description}: invoice net {net:.2f}, PO net {expected:.2f}.',
        )
        allocations.append((line['id'], item.quantity, net * tax_multiplier, net))

    if len(allocations) == len(invoice.items):
        check(
            'R07',
            close(sum(allocation[3] for allocation in allocations), invoice.subtotal)
            and close(sum(allocation[2] for allocation in allocations), invoice.total),
            'Invoice subtotal and total must match the PO tax rates.',
        )
    return results, allocations
