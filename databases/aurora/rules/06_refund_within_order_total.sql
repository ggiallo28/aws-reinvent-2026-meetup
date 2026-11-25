-- RULE: "The refunds on an order cannot add up to more than the order total."
-- Layer: database. A CHECK cannot read other rows, so this is a trigger. Decided with the other rows, across sessions.
-- The message carries the remaining amount, which the talking layer (guards/errors.py) turns into the valid value.
CREATE OR REPLACE FUNCTION check_refund_total() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    total_cents_v integer;
    used_cents    integer;
    remaining     integer;
BEGIN
    -- One insert per order at a time, until commit: key (6, order) cannot meet the daily rule's key (7, customer).
    PERFORM pg_advisory_xact_lock(6, hashtext(NEW.order_id));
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

DROP TRIGGER IF EXISTS refund_within_order_total ON refunds;
CREATE TRIGGER refund_within_order_total
    BEFORE INSERT ON refunds
    FOR EACH ROW EXECUTE FUNCTION check_refund_total();
