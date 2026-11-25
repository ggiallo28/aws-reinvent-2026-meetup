# S3 Vectors: the database decides by index, not by filter

**Rule:** "A customer can search only the documents of their own tier."
**Layer:** database (IAM on the vector index). **Decided by:** IAM, not by the tool code.

Design: one index per tier (`policy-standard`, `policy-premium`). Each tier has a role made from `index-read.policy.json`, with the
ARN of that one index. The tool Lambda assumes the role of the customer's **real** tier (read from Aurora with row security). If a
standard customer asks for the premium index, IAM answers `AccessDenied`.

## The contrast: a filter is a request, not a control
The index `policy-all` holds both tiers and the tier is a **metadata filter chosen by the caller** (`search_policy_docs_shared`).
Nothing enforces it: a standard customer who asks for `tier_filter = premium` gets the premium documents. S3 Vectors has no
IAM condition on metadata (only tags and encryption), so a per-vector rule cannot be written. Where a rule must hold, split the
data into indexes and scope IAM per index.

`{{INDEX_ARN}}` is replaced by the CDK (`rulesdemo/agentcore/cdk/lib/data-layer.ts`), which reads this file.
The vectors are fake (a hash of the text): the demo is about who may read which index, not about retrieval quality.
