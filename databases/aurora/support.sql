-- Support tables, in `public` only.
-- The daily refund limit is business data per tier, not a constant in the code.
CREATE TABLE IF NOT EXISTS tier_limits (
    tier               text PRIMARY KEY,
    daily_refund_cents integer NOT NULL
);
ALTER TABLE tier_limits DROP CONSTRAINT IF EXISTS tier_limit_tier_valid,
    ADD CONSTRAINT tier_limit_tier_valid CHECK (tier IN ('standard', 'premium'));
ALTER TABLE tier_limits DROP CONSTRAINT IF EXISTS tier_limit_positive,
    ADD CONSTRAINT tier_limit_positive CHECK (daily_refund_cents > 0);
GRANT SELECT ON tier_limits TO agent_writer, approver;

-- Rejection log of the tool layer: counts rejections per customer, subject (the order) and rule, so the tool can stop an
-- agent that keeps failing the same rule (three rejections, then a person).
CREATE TABLE IF NOT EXISTS rejection_log (
    id          bigserial PRIMARY KEY,
    customer_id text NOT NULL REFERENCES customers (customer_id),
    subject     text NOT NULL,
    rule        text NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE rejection_log ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS rejection_log_own_rows ON rejection_log;
CREATE POLICY rejection_log_own_rows ON rejection_log FOR ALL TO agent_writer
    USING (customer_id = current_setting('app.customer_id', true))
    WITH CHECK (customer_id = current_setting('app.customer_id', true));
DROP POLICY IF EXISTS rejection_log_approver_read ON rejection_log;
CREATE POLICY rejection_log_approver_read ON rejection_log FOR SELECT TO approver USING (true);
GRANT SELECT ON rejection_log TO agent_writer, approver;
GRANT INSERT (customer_id, subject, rule) ON rejection_log TO agent_writer;
GRANT USAGE ON SEQUENCE rejection_log_id_seq TO agent_writer;

-- Audit log: every tool call, written by the tool layer, read by a verifier with the admin role.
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
