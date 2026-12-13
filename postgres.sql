-- Kept outside the public schema exposed by the Supabase Data API.
CREATE SCHEMA IF NOT EXISTS upgrader;
REVOKE ALL ON SCHEMA upgrader FROM PUBLIC;
SET LOCAL search_path TO upgrader, pg_catalog;

CREATE TABLE IF NOT EXISTS users (
    user_id bigint PRIMARY KEY,
    username text NOT NULL DEFAULT '',
    stars numeric(20,2) NOT NULL DEFAULT 0 CHECK(stars >= 0),
    deposited_stars numeric(20,2) NOT NULL DEFAULT 0 CHECK(deposited_stars >= 0),
    inventory text NOT NULL DEFAULT '[]',
    referrer_id bigint,
    ref_counted integer NOT NULL DEFAULT 0,
    referrals_count integer NOT NULL DEFAULT 0,
    last_daily_spin bigint NOT NULL DEFAULT 0,
    dop_progress integer NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS referral_links_used (
    invited_user_id bigint PRIMARY KEY, referrer_id bigint NOT NULL, created_at bigint NOT NULL
);
CREATE TABLE IF NOT EXISTS promocodes (
    code text PRIMARY KEY, reward numeric(20,2) NOT NULL, max_uses integer NOT NULL,
    used_count integer NOT NULL DEFAULT 0, rowid bigint GENERATED ALWAYS AS IDENTITY
);
CREATE TABLE IF NOT EXISTS promo_activations (
    user_id bigint NOT NULL, code text NOT NULL, PRIMARY KEY(user_id,code)
);
CREATE TABLE IF NOT EXISTS operations (
    uid bigint, key text, kind text, params text, result text, created bigint,
    rowid bigint GENERATED ALWAYS AS IDENTITY, PRIMARY KEY(uid,key)
);
CREATE TABLE IF NOT EXISTS checkout_holds (
    query_id text PRIMARY KEY, uid bigint NOT NULL, amount bigint NOT NULL, created bigint NOT NULL
);
CREATE TABLE IF NOT EXISTS payments (
    charge text PRIMARY KEY, uid bigint NOT NULL, amount bigint NOT NULL, payload text, created bigint
);
CREATE TABLE IF NOT EXISTS withdrawals (
    uid bigint, key text, item text, destination text, status text, created bigint,
    rowid bigint GENERATED ALWAYS AS IDENTITY, PRIMARY KEY(uid,key)
);
CREATE TABLE IF NOT EXISTS stock (
    serial text PRIMARY KEY, instance text UNIQUE, sent integer DEFAULT 0
);
CREATE TABLE IF NOT EXISTS ledger (
    uid bigint, delta_cents bigint, balance_cents bigint, created bigint,
    rowid bigint GENERATED ALWAYS AS IDENTITY
);
CREATE OR REPLACE FUNCTION upgrader.balance_log() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog AS $$
BEGIN
    INSERT INTO upgrader.ledger(uid,delta_cents,balance_cents,created)
    VALUES(NEW.user_id,round(100*(NEW.stars-OLD.stars)),round(100*NEW.stars),
           floor(extract(epoch FROM clock_timestamp())));
    RETURN NEW;
END
$$;
CREATE OR REPLACE TRIGGER balance_log AFTER UPDATE OF stars ON users
FOR EACH ROW WHEN (OLD.stars IS DISTINCT FROM NEW.stars)
EXECUTE FUNCTION upgrader.balance_log();
CREATE INDEX IF NOT EXISTS referrals ON users(referrer_id,ref_counted);
CREATE INDEX IF NOT EXISTS ledger_uid ON ledger(uid,rowid);
CREATE INDEX IF NOT EXISTS payment_uid ON payments(uid,created);
CREATE INDEX IF NOT EXISTS operation_uid ON operations(uid,rowid);
CREATE INDEX IF NOT EXISTS withdrawal_uid ON withdrawals(uid,rowid);
REVOKE ALL ON ALL TABLES IN SCHEMA upgrader FROM PUBLIC;
