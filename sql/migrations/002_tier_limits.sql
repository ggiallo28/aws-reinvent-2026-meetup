-- The daily refund limit is business data, per tier, not a constant in the code. Idempotent: the loader runs every
-- migration on each deployment.
CREATE TABLE IF NOT EXISTS tier_limits (
    tier               text PRIMARY KEY,
    daily_refund_cents integer NOT NULL,
    CONSTRAINT tier_limit_tier_valid CHECK (tier IN ('standard', 'premium')),
    CONSTRAINT tier_limit_positive CHECK (daily_refund_cents > 0)
);

INSERT INTO tier_limits (tier, daily_refund_cents) VALUES ('standard', 30000), ('premium', 100000)
    ON CONFLICT (tier) DO NOTHING;

GRANT SELECT ON tier_limits TO agent_writer, approver;

CREATE OR REPLACE FUNCTION check_refund_daily_limit() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    used_today  integer;
    daily_limit integer;
    remaining   integer;
BEGIN
    SELECT t.daily_refund_cents INTO daily_limit
      FROM customers c JOIN tier_limits t ON t.tier = c.tier
     WHERE c.customer_id = NEW.customer_id;
    IF daily_limit IS NULL THEN
        RETURN NEW;  -- unknown customer: the foreign key reports it
    END IF;
    SELECT COALESCE(sum(amount_cents), 0) INTO used_today
      FROM refunds
     WHERE customer_id = NEW.customer_id AND status <> 'rejected'
       AND created_at > now() - interval '24 hours'
       AND refund_id IS DISTINCT FROM NEW.refund_id;
    remaining := daily_limit - used_today;
    IF NEW.amount_cents > remaining THEN
        RAISE EXCEPTION 'refund_daily_limit: amount % exceeds remaining % in the last 24 hours for customer %',
            NEW.amount_cents, remaining, NEW.customer_id
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;
