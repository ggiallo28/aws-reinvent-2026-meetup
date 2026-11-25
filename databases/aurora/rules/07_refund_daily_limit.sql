-- RULE: "A customer can be refunded at most the daily limit of their tier in any 24 hours."
-- Layer: database. Dogwood cannot hold this: its memory is one session and at most 24 hours; a new session starts from zero.
-- The limit is read from tier_limits (business data), so changing the row changes the behaviour with no code change.
CREATE OR REPLACE FUNCTION check_refund_daily_limit() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    used_today  integer;
    daily_limit integer;
    remaining   integer;
BEGIN
    -- One insert per customer at a time, until commit: key (7, customer) cannot meet the total rule's key (6, order).
    PERFORM pg_advisory_xact_lock(7, hashtext(NEW.customer_id));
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

DROP TRIGGER IF EXISTS refund_daily_limit ON refunds;
CREATE TRIGGER refund_daily_limit
    BEFORE INSERT ON refunds
    FOR EACH ROW EXECUTE FUNCTION check_refund_daily_limit();
