// RULE: "Only support managers can issue refunds."
// Layer: Cedar, caller identity from the token. Verified on AWS 2026-11-25 (rulesdemo/policy_checks.py).
// The group claim of a Cognito access token is `cognito:groups`; it arrives as JSON text, so use `like`.
// The guard hasTag is mandatory. The policy must be limited to OAuth users: without `is AgentCore::OAuthUser`
// the service rejects it ("Overly Restrictive": it would deny every IAM caller).
forbid (
    principal is AgentCore::OAuthUser,
    action == AgentCore::Action::"refunds___issue_refund",
    resource == AgentCore::Gateway::"<gateway-arn>"
)
unless { principal.hasTag("cognito:groups") && principal.getTag("cognito:groups") like "*support_manager*" };
