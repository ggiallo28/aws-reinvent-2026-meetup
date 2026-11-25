import { AgentCoreApplication, type AgentCoreApplicationProps } from '@aws/agentcore-cdk';
import { CfnOutput, Duration, RemovalPolicy, Stack, type StackProps } from 'aws-cdk-lib';
import { aws_bedrockagentcore as bedrockagentcore } from 'aws-cdk-lib';
import { DataLayer } from './data-layer';
import * as cognito from 'aws-cdk-lib/aws-cognito';
import * as iam from 'aws-cdk-lib/aws-iam';
import * as lambda from 'aws-cdk-lib/aws-lambda';
import { Construct } from 'constructs';

export interface AgentCoreStackProps extends StackProps {
  /** Props for the AgentCore application, produced by transformAgentCoreJson from agentcore/agentcore.json. */
  application: AgentCoreApplicationProps;
}

/**
 * The stack the AgentCore CLI deploys. Everything declared in agentcore/agentcore.json is
 * created by the AgentCoreApplication construct. Add your own resources below it and wire
 * them to your runtimes and harnesses through the application's accessors.
 */
export class AgentCoreStack extends Stack {
  public readonly application: AgentCoreApplication;

  constructor(scope: Construct, id: string, props: AgentCoreStackProps) {
    super(scope, id, props);
    this.application = new AgentCoreApplication(this, 'Application', props.application);

    // Aurora, DynamoDB, S3 Vectors, the tool Lambda and the loader.
    new DataLayer(this, 'Data');

    // Spike tool: issue_refund stub. No database yet. The gateway passes the tool input as the event.
    const issueRefund = new lambda.Function(this, 'IssueRefund', {
      functionName: 'rulesdemo-issue-refund',
      runtime: lambda.Runtime.PYTHON_3_12,
      handler: 'index.handler',
      timeout: Duration.seconds(10),
      code: lambda.Code.fromInline(
        [
          'import json',
          'def handler(event, context):',
          '    amount = int(event.get("amount_cents", 0))',
          '    return {"status": "refunded", "order_id": event.get("order_id"), "amount_cents": amount}',
        ].join('\n'),
      ),
    });
    new CfnOutput(this, 'IssueRefundArn', { value: issueRefund.functionArn });

    // Menu tools: verify_customer, read_customer_pii, send_email. One Lambda, dispatch on the tool name.
    const menuTools = new lambda.Function(this, 'MenuTools', {
      functionName: 'rulesdemo-menu-tools',
      runtime: lambda.Runtime.PYTHON_3_12,
      handler: 'index.handler',
      timeout: Duration.seconds(10),
      code: lambda.Code.fromInline(
        [
          'def handler(event, context):',
          '    name = (context.client_context.custom or {}).get("bedrockAgentCoreToolName", "")',
          '    tool = name.split("___")[-1]',
          '    if tool == "verify_customer":',
          '        return {"verified": True, "order_id": event.get("order_id")}',
          '    if tool == "read_customer_pii":',
          '        return {"customer_id": event.get("customer_id"), "name": "Customer A", "email": "a@example.invalid"}',
          '    if tool == "send_email":',
          '        return {"sent": True, "to": event.get("to")}',
          '    return {"error": "unknown tool " + tool}',
        ].join('\n'),
      ),
    });
    new CfnOutput(this, 'MenuToolsArn', { value: menuTools.functionArn });

    // Identity spike: does the end user's identity reach a Lambda tool behind a JWT gateway?
    const pool = new cognito.UserPool(this, 'Users', {
      userPoolName: 'rulesdemo-users',
      selfSignUpEnabled: false,
      signInAliases: { username: true },
      removalPolicy: RemovalPolicy.DESTROY,
    });
    const poolClient = pool.addClient('Web', {
      userPoolClientName: 'rulesdemo-client',
      authFlows: { userPassword: true },
      generateSecret: false,
    });
    new cognito.CfnUserPoolGroup(this, 'ManagerGroup', { userPoolId: pool.userPoolId, groupName: 'support_manager' });
    new CfnOutput(this, 'PoolId', { value: pool.userPoolId });
    new CfnOutput(this, 'PoolClientId', { value: poolClient.userPoolClientId });

    const whoami = new lambda.Function(this, 'Whoami', {
      functionName: 'rulesdemo-whoami',
      runtime: lambda.Runtime.PYTHON_3_12,
      handler: 'index.handler',
      timeout: Duration.seconds(10),
      code: lambda.Code.fromInline(
        [
          'import json',
          'def handler(event, context):',
          '    cc = getattr(context, "client_context", None)',
          '    custom = dict(cc.custom) if cc is not None and getattr(cc, "custom", None) else None',
          '    return {"event": event, "client_context_custom": custom}',
        ].join('\n'),
      ),
    });
    new CfnOutput(this, 'WhoamiArn', { value: whoami.functionArn });

    // REQUEST interceptor: copies the caller's claims from the inbound JWT into the tool arguments.
    const interceptorFn = new lambda.Function(this, 'IdentityInterceptor', {
      functionName: 'rulesdemo-identity-interceptor',
      runtime: lambda.Runtime.PYTHON_3_12,
      handler: 'index.handler',
      timeout: Duration.seconds(10),
      code: lambda.Code.fromInline(
        [
          'import base64, json',
          'def claims(token):',
          '    p = token.split(".")[1]',
          '    p += "=" * (-len(p) % 4)',
          '    return json.loads(base64.urlsafe_b64decode(p))',
          'def handler(event, context):',
          '    req = event["mcp"]["gatewayRequest"]',
          '    headers = req.get("headers", {})',
          '    body = req.get("body", {})',
          '    auth = headers.get("Authorization") or headers.get("authorization") or ""',
          '    if body.get("method") == "tools/call" and auth.startswith("Bearer "):',
          '        c = claims(auth[7:])',
          '        args = body.setdefault("params", {}).setdefault("arguments", {})',
          '        args["_caller"] = {"sub": c.get("sub"), "username": c.get("username"), "groups": c.get("cognito:groups"), "client_id": c.get("client_id"), "session": next((v for k, v in headers.items() if k.lower() == "x-amzn-bedrock-agentcore-policy-session-id"), None)}',
          '    return {"interceptorOutputVersion": "1.0", "mcp": {"transformedGatewayRequest": {"headers": headers, "body": body}}}',
        ].join('\n'),
      ),
    });
    new CfnOutput(this, 'InterceptorArn', { value: interceptorFn.functionArn });
    // Temporal (Dogwood) policies: the gateway mints a Workload Access Token per policy session.
    this.application.gateway('rulesgw').resource.role.addToPrincipalPolicy(
      new iam.PolicyStatement({
        sid: 'PolicySessionWorkloadIdentity',
        actions: [
          'bedrock-agentcore:GetWorkloadAccessToken',
          'bedrock-agentcore:GetWorkloadAccessTokenForJWT',
          'bedrock-agentcore:GetWorkloadAccessTokenForUserId',
        ],
        resources: [
          `arn:aws:bedrock-agentcore:${this.region}:${this.account}:workload-identity-directory/default`,
          `arn:aws:bedrock-agentcore:${this.region}:${this.account}:workload-identity-directory/default/workload-identity/rulesdemo-default-rulesgw-*`,
        ],
      }),
    );
    this.application
      .gateway('rulesgw')
      .resource.addInterceptor(bedrockagentcore.LambdaInterceptor.forRequest(interceptorFn, { passRequestHeaders: true }));

    // Example: give a runtime a DynamoDB table.
    //
    // import * as dynamodb from 'aws-cdk-lib/aws-dynamodb';
    // const orders = new dynamodb.Table(this, 'Orders', {
    //   partitionKey: { name: 'pk', type: dynamodb.AttributeType.STRING },
    // });
    // const checkout = this.application.runtime('checkout'); // or .harness('support')
    // checkout.grantReadWrite(orders);
    // checkout.addEnvironmentVariable('ORDERS_TABLE', orders.tableName);
  }
}
