-- The `unchecked` schema gets static copies of the demo rows; recreated on every deployment.
TRUNCATE ${schema}.customers;
TRUNCATE ${schema}.orders;
TRUNCATE ${schema}.identities;
INSERT INTO ${schema}.customers SELECT customer_id, name, email, tier FROM public.customers;
INSERT INTO ${schema}.orders SELECT order_id, customer_id, total_cents FROM public.orders;
INSERT INTO ${schema}.identities SELECT username, customer_id FROM public.identities;
