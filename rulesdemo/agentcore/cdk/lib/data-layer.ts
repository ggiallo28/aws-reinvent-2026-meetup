import * as crypto from 'crypto';
import * as fs from 'fs';
import * as path from 'path';
import { CfnOutput, CustomResource, Duration, RemovalPolicy, Stack } from 'aws-cdk-lib';
import * as dynamodb from 'aws-cdk-lib/aws-dynamodb';
import * as ec2 from 'aws-cdk-lib/aws-ec2';
import * as iam from 'aws-cdk-lib/aws-iam';
import * as lambda from 'aws-cdk-lib/aws-lambda';
import * as logs from 'aws-cdk-lib/aws-logs';
import * as rds from 'aws-cdk-lib/aws-rds';
import * as s3vectors from 'aws-cdk-lib/aws-s3vectors';
import * as secretsmanager from 'aws-cdk-lib/aws-secretsmanager';
import * as cr from 'aws-cdk-lib/custom-resources';
import { Construct } from 'constructs';

/**
 * The data layer of the demo, all serverless:
 *  - Aurora PostgreSQL Serverless v2 (Data API, scales to zero): constraints, foreign keys, triggers, roles, row security
 *  - DynamoDB on demand: per-customer preferences, access decided by IAM through a session tag
 *  - S3 Vectors: one index per tier, access decided by IAM per index, plus a shared index for the best-effort contrast
 *  - the tool Lambda that sits behind the gateway, and a loader that applies the schema and the demo data
 */
export class DataLayer extends Construct {
  public readonly toolsFunction: lambda.Function;

  constructor(scope: Construct, id: string) {
    super(scope, id);
    const stack = Stack.of(this);
    // dist/lib -> dist -> cdk -> agentcore -> rulesdemo
    const rulesdemo = path.resolve(__dirname, '..', '..', '..', '..');
    const repo = path.resolve(rulesdemo, '..');

    // Stage the SQL and the classifier next to the Lambda code, so there is one source of truth for each.
    const loaderDir = path.join(rulesdemo, 'lambdas', 'schema_loader');
    const toolsDir = path.join(rulesdemo, 'lambdas', 'tools');
    fs.mkdirSync(path.join(loaderDir, 'sql'), { recursive: true });
    for (const f of ['schema.sql', 'seed.sql']) fs.copyFileSync(path.join(repo, 'sql', f), path.join(loaderDir, 'sql', f));
    fs.mkdirSync(path.join(loaderDir, 'sql', 'migrations'), { recursive: true });
    const migrationFiles = fs.readdirSync(path.join(repo, 'sql', 'migrations')).filter((f) => f.endsWith('.sql')).sort();
    for (const f of migrationFiles) fs.copyFileSync(path.join(repo, 'sql', 'migrations', f), path.join(loaderDir, 'sql', 'migrations', f));
    fs.copyFileSync(path.join(repo, 'refundguard', 'errors.py'), path.join(toolsDir, 'errors.py'));
    const sqlHash = crypto
      .createHash('sha256')
      .update(fs.readFileSync(path.join(loaderDir, 'sql', 'schema.sql')))
      .update(fs.readFileSync(path.join(loaderDir, 'sql', 'seed.sql')))
      .update(migrationFiles.map((f) => fs.readFileSync(path.join(loaderDir, 'sql', 'migrations', f), 'utf8')).join('\n'))
      .digest('hex');

    // ---- Aurora ----------------------------------------------------------------------------------------------
    const vpc = new ec2.Vpc(this, 'Vpc', {
      maxAzs: 2,
      natGateways: 0,
      subnetConfiguration: [{ name: 'isolated', subnetType: ec2.SubnetType.PRIVATE_ISOLATED }],
    });
    const cluster = new rds.DatabaseCluster(this, 'Aurora', {
      engine: rds.DatabaseClusterEngine.auroraPostgres({ version: rds.AuroraPostgresEngineVersion.VER_16_13 }),
      writer: rds.ClusterInstance.serverlessV2('Writer'),
      serverlessV2MinCapacity: 0,
      serverlessV2MaxCapacity: 2,
      serverlessV2AutoPauseDuration: Duration.minutes(15),
      enableDataApi: true,
      vpc,
      vpcSubnets: { subnetType: ec2.SubnetType.PRIVATE_ISOLATED },
      defaultDatabaseName: 'refunds',
      credentials: rds.Credentials.fromGeneratedSecret('opsadmin'),
      storageEncrypted: true,
      deletionProtection: false,
      removalPolicy: RemovalPolicy.DESTROY,
    });
    const roleSecret = (name: string) =>
      new secretsmanager.Secret(this, name + 'Secret', {
        generateSecretString: {
          secretStringTemplate: JSON.stringify({ username: name }),
          generateStringKey: 'password',
          excludePunctuation: true,
          passwordLength: 32,
        },
        removalPolicy: RemovalPolicy.DESTROY,
      });
    const agentSecret = roleSecret('agent_writer');
    const approverSecret = roleSecret('approver');

    // ---- DynamoDB --------------------------------------------------------------------------------------------
    const table = new dynamodb.Table(this, 'Preferences', {
      tableName: 'rulesdemo-preferences',
      partitionKey: { name: 'customer_id', type: dynamodb.AttributeType.STRING },
      billingMode: dynamodb.BillingMode.PAY_PER_REQUEST,
      removalPolicy: RemovalPolicy.DESTROY,
    });

    // ---- S3 Vectors ------------------------------------------------------------------------------------------
    const bucketName = `rulesdemo-vectors-${stack.account}`;
    const bucket = new s3vectors.CfnVectorBucket(this, 'VectorBucket', { vectorBucketName: bucketName });
    const makeIndex = (idName: string, indexName: string) => {
      const idx = new s3vectors.CfnIndex(this, idName, {
        vectorBucketName: bucketName,
        indexName,
        dataType: 'float32',
        dimension: 8,
        distanceMetric: 'cosine',
      });
      idx.addDependency(bucket);
      return idx;
    };
    const idxStandard = makeIndex('IndexStandard', 'policy-standard');
    const idxPremium = makeIndex('IndexPremium', 'policy-premium');
    const idxShared = makeIndex('IndexShared', 'policy-all');

    // ---- IAM: the tool Lambda's role, and the roles it assumes so that IAM (not code) decides -----------------
    const toolsRole = new iam.Role(this, 'ToolsRole', {
      assumedBy: new iam.ServicePrincipal('lambda.amazonaws.com'),
      managedPolicies: [iam.ManagedPolicy.fromAwsManagedPolicyName('service-role/AWSLambdaBasicExecutionRole')],
    });
    const trust = new iam.ArnPrincipal(toolsRole.roleArn);

    // DynamoDB: only the item whose key equals the customer carried in the session tag.
    const prefsRole = new iam.Role(this, 'PreferencesRole', { assumedBy: trust.withSessionTags() });
    prefsRole.addToPolicy(
      new iam.PolicyStatement({
        actions: ['dynamodb:GetItem'],
        resources: [table.tableArn],
        conditions: { 'ForAllValues:StringEquals': { 'dynamodb:LeadingKeys': ['${aws:PrincipalTag/customer_id}'] } },
      }),
    );
    // S3 Vectors: one role per index, so a standard customer cannot read the premium index whatever the code asks.
    const vectorRole = (name: string, idx: s3vectors.CfnIndex) => {
      const r = new iam.Role(this, name, { assumedBy: trust });
      r.addToPolicy(new iam.PolicyStatement({ actions: ['s3vectors:QueryVectors', 's3vectors:GetVectors'], resources: [idx.attrIndexArn] }));
      return r;
    };
    const vecStandard = vectorRole('VectorsStandardRole', idxStandard);
    const vecPremium = vectorRole('VectorsPremiumRole', idxPremium);
    const vecShared = vectorRole('VectorsSharedRole', idxShared);

    toolsRole.addToPolicy(new iam.PolicyStatement({
      actions: ['sts:AssumeRole', 'sts:TagSession'],
      resources: [prefsRole.roleArn, vecStandard.roleArn, vecPremium.roleArn, vecShared.roleArn],
    }));
    toolsRole.addToPolicy(new iam.PolicyStatement({
      actions: ['rds-data:ExecuteStatement', 'rds-data:BeginTransaction', 'rds-data:CommitTransaction', 'rds-data:RollbackTransaction'],
      resources: [cluster.clusterArn],
    }));
    agentSecret.grantRead(toolsRole);

    const logGroup = (name: string) =>
      new logs.LogGroup(this, name + 'Logs', {
        logGroupName: '/aws/lambda/' + name,
        retention: logs.RetentionDays.ONE_WEEK,
        removalPolicy: RemovalPolicy.DESTROY,
      });

    // ---- Tool Lambda (behind the gateway) ----------------------------------------------------------------------
    this.toolsFunction = new lambda.Function(this, 'Tools', {
      functionName: 'rulesdemo-tools',
      runtime: lambda.Runtime.PYTHON_3_12,
      handler: 'handler.handler',
      code: lambda.Code.fromAsset(toolsDir),
      role: toolsRole,
      logGroup: logGroup('rulesdemo-tools'),
      timeout: Duration.seconds(60),
      environment: {
        CLUSTER_ARN: cluster.clusterArn,
        AGENT_SECRET_ARN: agentSecret.secretArn,
        DATABASE: 'refunds',
        DB_PROFILE: 'constrained',
        REJECTION_MODE: 'instructive',
        ESCALATE_AFTER: '3',
        PREFS_TABLE: table.tableName,
        PREFS_ROLE_ARN: prefsRole.roleArn,
        VECTOR_BUCKET: bucketName,
        VEC_ROLE_STANDARD_ARN: vecStandard.roleArn,
        VEC_ROLE_PREMIUM_ARN: vecPremium.roleArn,
        VEC_ROLE_SHARED_ARN: vecShared.roleArn,
      },
    });

    // ---- Loader: schema, roles' passwords, demo rows and vectors ------------------------------------------------
    const loader = new lambda.Function(this, 'Loader', {
      functionName: 'rulesdemo-data-loader',
      runtime: lambda.Runtime.PYTHON_3_12,
      handler: 'handler.on_event',
      code: lambda.Code.fromAsset(loaderDir),
      logGroup: logGroup('rulesdemo-data-loader'),
      timeout: Duration.minutes(5),
      environment: {
        CLUSTER_ARN: cluster.clusterArn,
        ADMIN_SECRET_ARN: cluster.secret!.secretArn,
        DATABASE: 'refunds',
        ROLE_SECRETS: JSON.stringify({ agent_writer: agentSecret.secretArn, approver: approverSecret.secretArn }),
        PREFS_TABLE: table.tableName,
        VECTOR_BUCKET: bucketName,
      },
    });
    cluster.grantDataApiAccess(loader);
    cluster.secret!.grantRead(loader);
    agentSecret.grantRead(loader);
    approverSecret.grantRead(loader);
    table.grantWriteData(loader);
    loader.addToRolePolicy(new iam.PolicyStatement({
      actions: ['s3vectors:PutVectors'],
      resources: [idxStandard.attrIndexArn, idxPremium.attrIndexArn, idxShared.attrIndexArn],
    }));
    const provider = new cr.Provider(this, 'LoaderProvider', { onEventHandler: loader });
    const load = new CustomResource(this, 'LoadData', { serviceToken: provider.serviceToken, properties: { SqlHash: sqlHash } });
    load.node.addDependency(cluster);
    load.node.addDependency(table);
    load.node.addDependency(idxStandard, idxPremium, idxShared);

    new CfnOutput(this, 'ToolsArn', { value: this.toolsFunction.functionArn });
    new CfnOutput(this, 'ClusterArn', { value: cluster.clusterArn });
    new CfnOutput(this, 'VectorBucketName', { value: bucketName });
  }
}
