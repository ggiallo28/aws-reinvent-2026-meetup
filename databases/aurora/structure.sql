-- Structure only: tables, types, NOT NULL, primary keys. No business rules here (they are in rules/).
-- Applied twice, to the schema `public` (which then gets the rules) and to `unchecked` (which does not, for the ablation).
CREATE SCHEMA IF NOT EXISTS ${schema};

CREATE TABLE IF NOT EXISTS ${schema}.customers (
    customer_id text PRIMARY KEY,
    name        text NOT NULL,
    email       text NOT NULL,
    tier        text NOT NULL DEFAULT 'standard'
);

CREATE TABLE IF NOT EXISTS ${schema}.orders (
    order_id    text PRIMARY KEY,
    customer_id text NOT NULL,
    total_cents integer NOT NULL
);

-- Maps the user name in the token to a customer. Set up by the deployment, read by the tool layer.
CREATE TABLE IF NOT EXISTS ${schema}.identities (
    username    text PRIMARY KEY,
    customer_id text NOT NULL
);

CREATE TABLE IF NOT EXISTS ${schema}.refunds (
    refund_id    bigserial PRIMARY KEY,
    order_id     text NOT NULL,
    customer_id  text NOT NULL,
    amount_cents integer NOT NULL,
    status       text NOT NULL DEFAULT 'draft',
    approved_by  text,
    created_by   text NOT NULL DEFAULT current_user,
    created_at   timestamptz NOT NULL DEFAULT now()
);
