-- Fictional demo data.
INSERT INTO customers (customer_id, name, email, tier) VALUES
    ('C-100', 'Customer A', 'a@example.invalid', 'standard'),
    ('C-200', 'Customer B', 'b@example.invalid', 'premium');
INSERT INTO orders VALUES
    ('O-1001', 'C-100', 5000),
    ('O-1002', 'C-100', 20000),
    ('O-1003', 'C-100', 20000),
    ('O-1004', 'C-100', 20000),
    ('O-2001', 'C-200', 8000);
-- User names in the identity provider. manager1 acts as support staff and is mapped to C-100 for the demo.
INSERT INTO identities (username, customer_id) VALUES
    ('customer1', 'C-100'),
    ('customer2', 'C-200'),
    ('manager1', 'C-100');
