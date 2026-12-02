INSERT INTO vendors VALUES ('V1','ABC Technologies',true),('V2','XYZ Solutions',true) ON CONFLICT DO NOTHING;
INSERT INTO purchase_orders VALUES ('PO-101','V1','INR',59000,true),('PO-201','V1','INR',59000,true),('PO-102','V2','INR',100000,true),('PO-103','V1','INR',73160,true) ON CONFLICT DO NOTHING;
INSERT INTO po_items VALUES ('L101','PO-101','Dell Monitor',10,5000,18),('L201','PO-201','Dell Monitor',10,5000,18),('L102','PO-102','Laptop',100,1000,0),('L103A','PO-103','Laptop',1,50000,18),('L103B','PO-103','Monitor',1,10000,18),('L103C','PO-103','Keyboard',1,2000,18) ON CONFLICT DO NOTHING;
