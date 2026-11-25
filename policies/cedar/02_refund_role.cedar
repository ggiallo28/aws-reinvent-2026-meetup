// RULE: "Only support managers refund."
// NAME: refund_managers_only
// KEY: role
// LAYER: Cedar, identity claim
// GUARANTEE: enforced by the engine (on the token claim)
// The group claim of a Cognito access token is `cognito:groups`; it arrives as JSON text, so the match uses `like`.
// The hasTag guard is mandatory. Without `is AgentCore::OAuthUser` the service rejects the policy as Overly Restrictive.
forbid (principal is AgentCore::OAuthUser, action == AgentCore::Action::"refunds___issue_refund", resource == AgentCore::Gateway::"<gateway-arn>")
unless { principal.hasTag("cognito:groups") && principal.getTag("cognito:groups") like "*support_manager*" };
