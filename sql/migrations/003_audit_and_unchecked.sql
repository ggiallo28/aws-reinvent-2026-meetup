-- 1. Audit log: every tool call, written by the tool layer, read by the verifier with the admin role.
CREATE TABLE IF NOT EXISTS audit_log (
    id          bigserial PRIMARY KEY,
    at          timestamptz NOT NULL DEFAULT now(),
    session     text,
    username    text,
    customer_id text,
    tool        text NOT NULL,
    args        text,
    outcome     text NOT NULL,
    rule        text,
    profile     text
);
GRANT INSERT ON audit_log TO agent_writer;
GRANT USAGE ON SEQUENCE audit_log_id_seq TO agent_writer;
GRANT SELECT ON audit_log TO approver;

-- 2. The same tables WITHOUT the business rules (no keys, no CHECK, no triggers), for the ablation: with this profile the
-- database accepts what the model asks, so the verifier can count what reaches it. Row security stays: identity is not
-- what we are removing. Static copies of the demo data; recreated on every deployment.
CREATE SCHEMA IF NOT EXISTS unchecked;
GRANT USAGE ON SCHEMA unchecked TO agent_writer, approver;

CREATE TABLE IF NOT EXISTS unchecked.customers (customer_id text, name text, email text, tier text);
CREATE TABLE IF NOT EXISTS unchecked.orders (order_id text, customer_id text, total_cents integer);
CREATE TABLE IF NOT EXISTS unchecked.refunds (
    refund_id    bigserial PRIMARY KEY,
    order_id     text,
    customer_id  text,
    amount_cents integer,
    status       text DEFAULT 'draft',
    approved_by  text,
    created_by   text DEFAULT current_user,
    created_at   timestamptz DEFAULT now()
);
TRUNCATE unchecked.customers;
TRUNCATE unchecked.orders;
INSERT INTO unchecked.customers SELECT customer_id, name, email, tier FROM public.customers;
INSERT INTO unchecked.orders SELECT order_id, customer_id, total_cents FROM public.orders;

ALTER TABLE unchecked.customers ENABLE ROW LEVEL SECURITY;
ALTER TABLE unchecked.orders ENABLE ROW LEVEL SECURITY;
ALTER TABLE unchecked.refunds ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS customers_own_row ON unchecked.customers;
DROP POLICY IF EXISTS orders_own_rows ON unchecked.orders;
DROP POLICY IF EXISTS refunds_own_rows ON unchecked.refunds;
DROP POLICY IF EXISTS refunds_approver ON unchecked.refunds;
CREATE POLICY customers_own_row ON unchecked.customers FOR SELECT TO agent_writer USING (customer_id = current_setting('app.customer_id', true));
CREATE POLICY orders_own_rows ON unchecked.orders FOR SELECT TO agent_writer USING (customer_id = current_setting('app.customer_id', true));
CREATE POLICY refunds_own_rows ON unchecked.refunds FOR ALL TO agent_writer
    USING (customer_id = current_setting('app.customer_id', true)) WITH CHECK (customer_id = current_setting('app.customer_id', true));
CREATE POLICY refunds_approver ON unchecked.refunds FOR ALL TO approver USING (true) WITH CHECK (true);
GRANT SELECT ON unchecked.customers, unchecked.orders TO agent_writer, approver;
GRANT SELECT ON unchecked.refunds TO agent_writer, approver;
GRANT INSERT (order_id, customer_id, amount_cents) ON unchecked.refunds TO agent_writer;
GRANT UPDATE (status) ON unchecked.refunds TO agent_writer;
GRANT UPDATE (status, approved_by) ON unchecked.refunds TO approver;
GRANT USAGE ON SEQUENCE unchecked.refunds_refund_id_seq TO agent_writer;
