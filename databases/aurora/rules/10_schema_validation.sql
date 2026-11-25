-- RULE: "Values must be valid: allowed values, formats, uniqueness, and every reference must exist."
-- Layer: database (schema validation). Every constraint has a fixed name that says which mistake it rejects: the talking
-- layer (guards/errors.py) reads the name from the error text and answers with the valid values.
ALTER TABLE customers DROP CONSTRAINT IF EXISTS customer_tier_valid,
    ADD CONSTRAINT customer_tier_valid CHECK (tier IN ('standard', 'premium'));
ALTER TABLE customers DROP CONSTRAINT IF EXISTS customer_email_format,
    ADD CONSTRAINT customer_email_format CHECK (email ~ '^[^@ ]+@[^@ ]+$');
ALTER TABLE customers DROP CONSTRAINT IF EXISTS customer_email_unique,
    ADD CONSTRAINT customer_email_unique UNIQUE (email);

ALTER TABLE orders DROP CONSTRAINT IF EXISTS orders_total_positive,
    ADD CONSTRAINT orders_total_positive CHECK (total_cents > 0);
ALTER TABLE orders DROP CONSTRAINT IF EXISTS orders_order_customer_key CASCADE,
    ADD CONSTRAINT orders_order_customer_key UNIQUE (order_id, customer_id);
ALTER TABLE orders DROP CONSTRAINT IF EXISTS orders_customer_exists,
    ADD CONSTRAINT orders_customer_exists FOREIGN KEY (customer_id) REFERENCES customers (customer_id);

ALTER TABLE identities DROP CONSTRAINT IF EXISTS identities_customer_exists,
    ADD CONSTRAINT identities_customer_exists FOREIGN KEY (customer_id) REFERENCES customers (customer_id);

ALTER TABLE refunds DROP CONSTRAINT IF EXISTS refund_amount_positive,
    ADD CONSTRAINT refund_amount_positive CHECK (amount_cents > 0);
ALTER TABLE refunds DROP CONSTRAINT IF EXISTS refund_status_valid,
    ADD CONSTRAINT refund_status_valid CHECK (status IN ('draft', 'needs_review', 'approved', 'rejected'));
ALTER TABLE refunds DROP CONSTRAINT IF EXISTS refund_order_belongs_to_customer,
    ADD CONSTRAINT refund_order_belongs_to_customer FOREIGN KEY (order_id, customer_id) REFERENCES orders (order_id, customer_id);
