-- Run in Supabase SQL Editor. Read only. No schema or table changes.
SELECT current_database() AS database_name, table_schema, table_name
FROM information_schema.tables
WHERE table_schema IN ('public','upgrader')
  AND table_name IN ('users','payments','operations','withdrawals','ledger','promocodes')
ORDER BY table_schema, table_name;

-- If the first query shows public.users or upgrader.users, substitute
-- the appropriate schema and your numeric Telegram ID before running separately:
-- SELECT user_id, stars, deposited_stars FROM public.users WHERE user_id = 123456789;
-- SELECT user_id, stars, deposited_stars FROM upgrader.users WHERE user_id = 123456789;
-- SELECT to_timestamp(created),amount FROM upgrader.payments WHERE uid = 123456789;
-- SELECT to_timestamp(created),status,item::jsonb->>'id' AS gift FROM upgrader.withdrawals WHERE uid = 123456789;
-- SELECT to_timestamp(created),delta_cents/100.0 AS delta,balance_cents/100.0 AS balance
-- FROM upgrader.ledger WHERE uid = 123456789 ORDER BY rowid DESC LIMIT 50;
