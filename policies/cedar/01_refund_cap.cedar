// RULE: "Refunds above 100.00 EUR are not allowed."
// Layer: Cedar, tool input. Guarantee: decided by the gateway on the call's own input.
// Needs: issue_refund declares amount_cents as an integer in the gateway schema.
// STATUS: draft, not validated against a real gateway.
forbid (
    principal,
    action == AgentCore::Action::"refunds___issue_refund",
    resource == AgentCore::Gateway::"<gateway-arn>"
)
when { context.input.amount_cents > 10000 };
