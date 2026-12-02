from decimal import Decimal as D
from backend.rules import financial,decide
from backend.schemas import Invoice

def test_valid():
    i=Invoice(subtotal=50000,tax=9000,total=59000,tax_inclusive=False,items=[dict(description='Monitor',quantity=10,unit_price=5000,amount=50000)])
    rules,alloc=financial(i,[dict(id='L1',description='Monitor',price=D(5000),tax_rate=D(18))],D(2))
    assert decide(rules)=='APPROVED' and alloc[0][2]==59000

def test_bundle_review():
    i=Invoice(subtotal=63000,tax=11340,total=74340,tax_inclusive=True,items=[dict(description='Workstation',quantity=1,unit_price=74340,amount=74340)])
    rules,_=financial(i,[dict(id='L1',description='Laptop',price=D(50000),tax_rate=D(18))],D(2)); assert decide(rules)=='MANUAL_REVIEW'

def test_precedence():
    assert decide([('a','MISSING',''),('b','REJECT','')])=='REJECTED'
