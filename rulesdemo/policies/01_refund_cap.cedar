forbid (
    principal,
    action == AgentCore::Action::"refunds___issue_refund",
    resource == AgentCore::Gateway::"arn:aws:bedrock-agentcore:us-east-1:<ACCOUNT_ID>:gateway/rulesdemo-default-rulesgw-hiblapo9r8"
)
when { context.input.amount_cents > 10000 };
