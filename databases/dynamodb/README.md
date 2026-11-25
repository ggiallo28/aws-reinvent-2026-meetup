# DynamoDB: the database decides by key

**Rule:** "A customer can read only the preferences stored under their own key."
**Layer:** database (IAM on the table). **Decided by:** IAM, not by the tool code.

How it works: the tool Lambda assumes the role of `preferences-by-customer.policy.json` with the customer as a **session tag**
(`customer_id`). The policy allows `GetItem` only when the partition key equals that tag (`dynamodb:LeadingKeys`). If the tool
asks for another customer's key, IAM answers `AccessDenied`; the tool code has no ownership check to get wrong.

`{{TABLE_ARN}}` is replaced by the CDK (`rulesdemo/agentcore/cdk/lib/data-layer.ts`), which reads this file: this file is what is deployed.
The trust policy of the role allows `sts:AssumeRole` and `sts:TagSession` to the tool Lambda's role only.
Checked on the live stack: customer1 reads its own item, asking for C-200 is denied.
