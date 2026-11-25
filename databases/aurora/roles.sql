-- Two database roles, no login here: the deployment sets their passwords from Secrets Manager.
--   agent_writer  what the agent's tools connect as: reads its own customer's rows, inserts drafts, moves a draft to needs_review
--   approver      a person: approves or rejects a draft; cannot insert
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'agent_writer') THEN
        CREATE ROLE agent_writer NOLOGIN;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'approver') THEN
        CREATE ROLE approver NOLOGIN;
    END IF;
END $$;
