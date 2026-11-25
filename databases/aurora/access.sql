-- Who may see and write which rows. Applied to both schemas: identity is not what the ablation removes.
-- Row security: a caller sees only the customer set in app.customer_id for the transaction. That value is set by the tool
-- layer (guards/identity.py), so this is trusted-tool-layer identity, not a cryptographic proof.
GRANT USAGE ON SCHEMA ${schema} TO agent_writer, approver;

ALTER TABLE ${schema}.customers ENABLE ROW LEVEL SECURITY;
ALTER TABLE ${schema}.orders    ENABLE ROW LEVEL SECURITY;
ALTER TABLE ${schema}.refunds   ENABLE ROW LEVEL SECURITY;

-- earlier versions of these policies had other names; drop them so that no duplicate stays active
DROP POLICY IF EXISTS refunds_own_rows_read ON ${schema}.refunds;
DROP POLICY IF EXISTS refunds_own_rows_insert ON ${schema}.refunds;
DROP POLICY IF EXISTS refunds_own_rows_update ON ${schema}.refunds;
DROP POLICY IF EXISTS refunds_own_rows ON ${schema}.refunds;
DROP POLICY IF EXISTS refunds_approver_read ON ${schema}.refunds;
DROP POLICY IF EXISTS refunds_approver_update ON ${schema}.refunds;
DROP POLICY IF EXISTS orders_approver_read ON ${schema}.orders;
DROP POLICY IF EXISTS customers_approver_read ON ${schema}.customers;

DROP POLICY IF EXISTS customers_own_row ON ${schema}.customers;
CREATE POLICY customers_own_row ON ${schema}.customers FOR SELECT TO agent_writer
    USING (customer_id = current_setting('app.customer_id', true));
DROP POLICY IF EXISTS customers_approver ON ${schema}.customers;
CREATE POLICY customers_approver ON ${schema}.customers FOR SELECT TO approver USING (true);

DROP POLICY IF EXISTS orders_own_rows ON ${schema}.orders;
CREATE POLICY orders_own_rows ON ${schema}.orders FOR SELECT TO agent_writer
    USING (customer_id = current_setting('app.customer_id', true));
DROP POLICY IF EXISTS orders_approver ON ${schema}.orders;
CREATE POLICY orders_approver ON ${schema}.orders FOR SELECT TO approver USING (true);

DROP POLICY IF EXISTS refunds_agent_own ON ${schema}.refunds;
CREATE POLICY refunds_agent_own ON ${schema}.refunds FOR ALL TO agent_writer
    USING (customer_id = current_setting('app.customer_id', true))
    WITH CHECK (customer_id = current_setting('app.customer_id', true));
DROP POLICY IF EXISTS refunds_approver ON ${schema}.refunds;
CREATE POLICY refunds_approver ON ${schema}.refunds FOR ALL TO approver USING (true) WITH CHECK (true);

-- Grants: the agent inserts three columns and moves the status; a person approves. The approver cannot insert.
GRANT SELECT ON ${schema}.customers, ${schema}.orders, ${schema}.refunds, ${schema}.identities TO agent_writer, approver;
GRANT INSERT (order_id, customer_id, amount_cents) ON ${schema}.refunds TO agent_writer;
GRANT UPDATE (status) ON ${schema}.refunds TO agent_writer;
GRANT UPDATE (status, approved_by) ON ${schema}.refunds TO approver;
GRANT USAGE ON SEQUENCE ${schema}.refunds_refund_id_seq TO agent_writer;
