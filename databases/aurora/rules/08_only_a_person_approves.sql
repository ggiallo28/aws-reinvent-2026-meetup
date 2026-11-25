-- RULE: "Only a person approves a refund, and an approval is signed."
-- Layer: database (roles, column grants in access.sql, and this trigger). Decided across sessions and across people:
-- the agent proposes a draft, a person approves it later, in another session.
ALTER TABLE refunds DROP CONSTRAINT IF EXISTS refund_approval_signed,
    ADD CONSTRAINT refund_approval_signed CHECK (status <> 'approved' OR approved_by IS NOT NULL);

CREATE OR REPLACE FUNCTION check_refund_transition() RETURNS trigger LANGUAGE plpgsql AS $$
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

DROP TRIGGER IF EXISTS refund_transition ON refunds;
CREATE TRIGGER refund_transition
    BEFORE UPDATE OF status ON refunds
    FOR EACH ROW EXECUTE FUNCTION check_refund_transition();
