-- Refund agent demo schema (PostgreSQL 16). Fictional data only.
-- Every rule has a fixed name. The tool layer reads that name from the error text.
-- Apply as an administrator on an empty database. Logins and passwords are created by the deployment, not here.

CREATE ROLE agent_writer NOLOGIN;
CREATE ROLE approver NOLOGIN;

-- Schema validation: types, NOT NULL, allowed values, format, uniqueness. Each rule has a fixed name.
CREATE TABLE customers (
    customer_id text PRIMARY KEY,
    name        text NOT NULL,
    email       text NOT NULL,
    tier        text NOT NULL DEFAULT 'standard',
    CONSTRAINT customer_tier_valid CHECK (tier IN ('standard', 'premium')),
    CONSTRAINT customer_email_format CHECK (email ~ '^[^@ ]+@[^@ ]+$'),
    CONSTRAINT customer_email_unique UNIQUE (email)
);

-- Maps the user name in the token to a customer. Set up by the deployment, read by the tool layer.
CREATE TABLE identities (
    username    text PRIMARY KEY,
    customer_id text NOT NULL REFERENCES customers (customer_id)
);

CREATE TABLE orders (
    order_id     text PRIMARY KEY,
    customer_id  text NOT NULL REFERENCES customers (customer_id),
    total_cents  integer NOT NULL,
    CONSTRAINT orders_total_positive CHECK (total_cents > 0),
    CONSTRAINT orders_order_customer_key UNIQUE (order_id, customer_id)
);

CREATE TABLE refunds (
    refund_id    bigserial PRIMARY KEY,
    order_id     text NOT NULL,
    customer_id  text NOT NULL,
    amount_cents integer NOT NULL,
    status       text NOT NULL DEFAULT 'draft',
    approved_by  text,
    created_by   text NOT NULL DEFAULT current_user,
    created_at   timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT refund_order_belongs_to_customer
        FOREIGN KEY (order_id, customer_id) REFERENCES orders (order_id, customer_id),
    CONSTRAINT refund_amount_positive CHECK (amount_cents > 0),
    CONSTRAINT refund_status_valid CHECK (status IN ('draft', 'needs_review', 'approved', 'rejected')),
    CONSTRAINT refund_approval_signed CHECK (status <> 'approved' OR approved_by IS NOT NULL)
);

-- Rule: the sum of live refunds on an order cannot exceed the order total.
-- A CHECK cannot read another table, so this is a trigger.
CREATE FUNCTION check_refund_total() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    total_cents_v integer;
    used_cents    integer;
    remaining     integer;
BEGIN
    SELECT total_cents INTO total_cents_v FROM orders WHERE order_id = NEW.order_id;
    IF total_cents_v IS NULL THEN
        RETURN NEW;  -- the foreign key reports the unknown order
    END IF;
    SELECT COALESCE(sum(amount_cents), 0) INTO used_cents
      FROM refunds
     WHERE order_id = NEW.order_id AND status <> 'rejected'
       AND refund_id IS DISTINCT FROM NEW.refund_id;
    remaining := total_cents_v - used_cents;
    IF NEW.amount_cents > remaining THEN
        RAISE EXCEPTION 'refund_within_order_total: amount % exceeds remaining % for order %',
            NEW.amount_cents, remaining, NEW.order_id
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER refund_within_order_total
    BEFORE INSERT ON refunds
    FOR EACH ROW EXECUTE FUNCTION check_refund_total();

-- Rule across sessions and orders: a customer can be refunded at most 30000 cents in any 24 hours.
-- Dogwood cannot hold this: its memory is one session and at most 24 hours; a new session starts from zero.
CREATE FUNCTION check_refund_daily_limit() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    used_today integer;
    remaining  integer;
BEGIN
    SELECT COALESCE(sum(amount_cents), 0) INTO used_today
      FROM refunds
     WHERE customer_id = NEW.customer_id AND status <> 'rejected'
       AND created_at > now() - interval '24 hours'
       AND refund_id IS DISTINCT FROM NEW.refund_id;
    remaining := 30000 - used_today;
    IF NEW.amount_cents > remaining THEN
        RAISE EXCEPTION 'refund_daily_limit: amount % exceeds remaining % in the last 24 hours for customer %',
            NEW.amount_cents, remaining, NEW.customer_id
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER refund_daily_limit
    BEFORE INSERT ON refunds
    FOR EACH ROW EXECUTE FUNCTION check_refund_daily_limit();

-- Rule: who may move a refund to which status.
-- The agent may only go draft -> needs_review. Only the approver decides.
CREATE FUNCTION check_refund_transition() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.status IS NOT DISTINCT FROM OLD.status THEN
        RETURN NEW;
    END IF;
    IF current_user = 'agent_writer' THEN
        IF NEW.status IN ('approved', 'rejected') THEN
            RAISE EXCEPTION 'refund_agent_cannot_approve: role agent_writer cannot set status %', NEW.status
                USING ERRCODE = 'check_violation';
        END IF;
        IF NOT (OLD.status = 'draft' AND NEW.status = 'needs_review') THEN
            RAISE EXCEPTION 'refund_transition_not_allowed: % to % is not allowed for agent_writer', OLD.status, NEW.status
                USING ERRCODE = 'check_violation';
        END IF;
    ELSIF current_user = 'approver' THEN
        IF NOT (OLD.status = 'needs_review' AND NEW.status IN ('approved', 'rejected')) THEN
            RAISE EXCEPTION 'refund_transition_not_allowed: % to % is not allowed for approver', OLD.status, NEW.status
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER refund_transition
    BEFORE UPDATE OF status ON refunds
    FOR EACH ROW EXECUTE FUNCTION check_refund_transition();

-- Row-level security: a caller sees only the customer set in app.customer_id.
-- The tool layer sets it inside each transaction (SET LOCAL). This is trusted-tool-layer identity,
-- not a cryptographic proof that the end user is that customer. Say so on stage.
ALTER TABLE customers ENABLE ROW LEVEL SECURITY;
ALTER TABLE orders  ENABLE ROW LEVEL SECURITY;
ALTER TABLE refunds ENABLE ROW LEVEL SECURITY;

CREATE POLICY customers_own_row ON customers FOR SELECT TO agent_writer
    USING (customer_id = current_setting('app.customer_id', true));
CREATE POLICY customers_approver_read ON customers FOR SELECT TO approver USING (true);
CREATE POLICY orders_own_rows ON orders FOR SELECT TO agent_writer
    USING (customer_id = current_setting('app.customer_id', true));
CREATE POLICY refunds_own_rows_read ON refunds FOR SELECT TO agent_writer
    USING (customer_id = current_setting('app.customer_id', true));
CREATE POLICY refunds_own_rows_insert ON refunds FOR INSERT TO agent_writer
    WITH CHECK (customer_id = current_setting('app.customer_id', true));
CREATE POLICY refunds_own_rows_update ON refunds FOR UPDATE TO agent_writer
    USING (customer_id = current_setting('app.customer_id', true))
    WITH CHECK (customer_id = current_setting('app.customer_id', true));

CREATE POLICY orders_approver_read ON orders FOR SELECT TO approver USING (true);
CREATE POLICY refunds_approver_read ON refunds FOR SELECT TO approver USING (true);
CREATE POLICY refunds_approver_update ON refunds FOR UPDATE TO approver USING (true) WITH CHECK (true);

-- Grants: the agent inserts three columns and moves the status. The approver cannot insert.
GRANT SELECT ON customers, orders TO agent_writer, approver;
GRANT SELECT ON identities TO agent_writer, approver;
GRANT SELECT ON refunds TO agent_writer, approver;
GRANT INSERT (order_id, customer_id, amount_cents) ON refunds TO agent_writer;
GRANT UPDATE (status) ON refunds TO agent_writer;
GRANT UPDATE (status, approved_by) ON refunds TO approver;
GRANT USAGE ON SEQUENCE refunds_refund_id_seq TO agent_writer;

-- Rejection log of the tool layer: counts rejections per customer, subject (the order) and rule, so the tool can
-- stop an agent that keeps failing the same rule (the escalation of the article: three rejections, then a person).
CREATE TABLE rejection_log (
    id          bigserial PRIMARY KEY,
    customer_id text NOT NULL REFERENCES customers (customer_id),
    subject     text NOT NULL,
    rule        text NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE rejection_log ENABLE ROW LEVEL SECURITY;
CREATE POLICY rejection_log_own_rows ON rejection_log FOR ALL TO agent_writer
    USING (customer_id = current_setting('app.customer_id', true))
    WITH CHECK (customer_id = current_setting('app.customer_id', true));
CREATE POLICY rejection_log_approver_read ON rejection_log FOR SELECT TO approver USING (true);
GRANT SELECT ON rejection_log TO agent_writer, approver;
GRANT INSERT (customer_id, subject, rule) ON rejection_log TO agent_writer;
GRANT USAGE ON SEQUENCE rejection_log_id_seq TO agent_writer;
