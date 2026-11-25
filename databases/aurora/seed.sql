-- Fictional demo data. Idempotent.
INSERT INTO tier_limits (tier, daily_refund_cents) VALUES ('standard', 30000), ('premium', 100000) ON CONFLICT (tier) DO NOTHING;
INSERT INTO customers (customer_id, name, email, tier) VALUES
    ('C-100', 'Customer A', 'a@example.invalid', 'standard'),
    ('C-200', 'Customer B', 'b@example.invalid', 'premium')
    ON CONFLICT (customer_id) DO NOTHING;
INSERT INTO orders (order_id, customer_id, total_cents) VALUES
    ('O-1001', 'C-100', 5000),
    ('O-1002', 'C-100', 20000),
    ('O-1003', 'C-100', 20000),
    ('O-1004', 'C-100', 20000),
    ('O-2001', 'C-200', 8000)
    ON CONFLICT (order_id) DO NOTHING;
-- User names in the identity provider. manager1 acts as support staff and is mapped to C-100 for the demo.
INSERT INTO identities (username, customer_id) VALUES
    ('customer1', 'C-100'),
    ('customer2', 'C-200'),
    ('manager1', 'C-100')
    ON CONFLICT (username) DO NOTHING;
