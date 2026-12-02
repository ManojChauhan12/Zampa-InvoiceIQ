-- Number existing invoices oldest first and allocate new numbers from the same sequence.
LOCK TABLE invoices IN ACCESS EXCLUSIVE MODE;

CREATE SEQUENCE IF NOT EXISTS invoice_display_id_seq OWNED BY invoices.display_id;

WITH legacy AS MATERIALIZED (
    SELECT id, nextval('invoice_display_id_seq')::text AS number
    FROM (
        SELECT id
        FROM invoices
        WHERE display_id = 'IQ-' || upper(left(replace(id::text, '-', ''), 12))
        ORDER BY created_at NULLS LAST, id
    ) AS ordered
)
UPDATE invoices
SET display_id = 'ID - ' || lpad(legacy.number, greatest(3, length(legacy.number)), '0')
FROM legacy
WHERE invoices.id = legacy.id;
