// RULE: "No refund above 100 EUR."
// NAME: refund_max_100_eur
// KEY: cap
// LAYER: Cedar, tool input
// GUARANTEE: enforced by the engine (decided by the gateway on the call's own input)
// VERSION: v1, the statement of cedar/01_refund_cap.cedar, copied for the analysis (the source stays the file the menu attaches)
// Needs: issue_refund declares amount_cents as an integer in the gateway schema.
forbid (principal, action == AgentCore::Action::"refunds___issue_refund", resource == AgentCore::Gateway::"<gateway-arn>")
when { context.input.amount_cents > 10000 };
