// Base permit so that the forbid policies are the only thing that blocks. Demo only.
// Without a permit, AgentCore denies by default and every forbid would be redundant.
// STATUS: draft.
permit (
    principal,
    action,
    resource == AgentCore::Gateway::"<gateway-arn>"
);
