// RULE: "Everything is allowed unless a forbid policy says otherwise." Demo only.
// NAME: base_permit
// KEY: none (attached by the project file at deploy time, not by the menu)
// LAYER: Cedar, base permit
// GUARANTEE: none on its own; without a permit AgentCore denies by default and every forbid would be redundant
permit (
    principal,
    action,
    resource == AgentCore::Gateway::"<gateway-arn>"
);
