-- Sign-in, and fixes to rights found while connecting the application to 0001_core.sql.

DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='app_auth') THEN CREATE ROLE app_auth NOLOGIN; END IF;
END $$;

-- 1. Fixes to 0001 ---------------------------------------------------------

-- Anything that is not explicitly a person's request is treated as a worker, which has fewer rights.
-- Before, an unknown role was treated as a person.
CREATE OR REPLACE FUNCTION current_actor() RETURNS text LANGUAGE sql STABLE AS $$
  SELECT CASE WHEN current_user = 'app_human' THEN 'human' ELSE 'worker' END $$;

-- audit() runs as its owner, so it reads the role setting instead of current_user. Same rule as above.
CREATE OR REPLACE FUNCTION audit(p_action text, p_subject text, p_detail jsonb DEFAULT '{}') RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path=public, pg_temp AS $$
DECLARE c uuid := ctx_company(); f uuid := ctx_firm(); s bigint; prev text; t timestamptz := clock_timestamp();
        k text := CASE WHEN current_setting('role')='app_human' THEN 'human' ELSE 'worker' END; a text;
BEGIN
  IF c IS NULL OR f IS NULL THEN RAISE EXCEPTION 'audit needs a firm and company context'; END IF;
  a := CASE k WHEN 'worker' THEN coalesce(nullif(current_setting('app.worker_name',true),''),'unnamed worker')
         ELSE coalesce(ctx_user()::text,'unknown') END;
  PERFORM pg_advisory_xact_lock(hashtextextended(c::text,2));
  SELECT seq, hash INTO s, prev FROM audit_event WHERE company_id=c ORDER BY seq DESC LIMIT 1;
  s := coalesce(s,0)+1; prev := coalesce(prev,'genesis');
  INSERT INTO audit_event VALUES (f,c,s,t,k,a,p_action,p_subject,p_detail,prev,
    audit_hash(prev,c,s,t,k,a,p_action,p_subject,p_detail));
  RETURN s;
END $$;

-- PostgreSQL looks in the caller's temporary tables first unless pg_temp is listed last. Without this,
-- a caller could shadow a real table inside a function that runs with the owner's rights.
DO $$ DECLARE f regprocedure; BEGIN
  FOR f IN SELECT p.oid FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
           WHERE n.nspname='public' AND p.prosecdef LOOP
    EXECUTE format('ALTER FUNCTION %s SET search_path = public, pg_temp', f);
  END LOOP;
  EXECUTE format('REVOKE ALL ON DATABASE %I FROM PUBLIC', current_database());
END $$;

-- A worker could not read its own company: the single policy also read company_access, which workers may not.
DROP POLICY my_companies ON company;
CREATE POLICY worker_company ON company TO app_worker USING (firm_id=ctx_firm() AND id=ctx_company());
CREATE POLICY my_companies ON company TO app_human USING (firm_id=ctx_firm() AND
  EXISTS (SELECT 1 FROM company_access a WHERE a.company_id=company.id AND a.user_id=ctx_user()));

-- People and access lists were readable across firms.
ALTER TABLE app_user ENABLE ROW LEVEL SECURITY;
ALTER TABLE company_access ENABLE ROW LEVEL SECURITY;
CREATE POLICY same_firm ON app_user TO app_human USING (firm_id=ctx_firm());
CREATE POLICY same_firm ON company_access TO app_human USING (firm_id=ctx_firm());

-- 2. Sign-in ---------------------------------------------------------------
ALTER TABLE app_user
  ADD COLUMN full_name text NOT NULL DEFAULT '',
  ADD COLUMN disabled_at timestamptz,
  ADD CONSTRAINT email_lower_case CHECK (email = lower(btrim(email)));

CREATE TABLE user_credential (
  user_id uuid PRIMARY KEY REFERENCES app_user,
  password_hash text NOT NULL CHECK (password_hash LIKE '$argon2id$%'),
  changed_at timestamptz NOT NULL DEFAULT now());

-- Only a fingerprint of the session token is stored, so a copy of this table opens no session.
CREATE TABLE user_session (
  token_sha256 text PRIMARY KEY CHECK (token_sha256 ~ '^[0-9a-f]{64}$'),
  user_id uuid NOT NULL REFERENCES app_user,
  created_at timestamptz NOT NULL DEFAULT now(),
  last_seen_at timestamptz NOT NULL DEFAULT now(),
  expires_at timestamptz NOT NULL,
  revoked_at timestamptz,
  CHECK (expires_at > created_at));
CREATE INDEX user_session_user ON user_session (user_id);

-- The email is stored as a fingerprint, because people sometimes type a password in the wrong box.
CREATE TABLE login_attempt (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  email_sha256 text NOT NULL,
  user_id uuid REFERENCES app_user,
  succeeded boolean NOT NULL,
  at timestamptz NOT NULL DEFAULT clock_timestamp());
CREATE INDEX login_attempt_recent ON login_attempt (email_sha256, at DESC);
CREATE TRIGGER ro BEFORE UPDATE OR DELETE ON login_attempt FOR EACH ROW EXECUTE FUNCTION no_change();

-- A new password ends every open session of that person.
CREATE FUNCTION end_sessions() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=public, pg_temp AS $$
BEGIN
  UPDATE user_session SET revoked_at=now() WHERE user_id=NEW.user_id AND revoked_at IS NULL;
  RETURN NULL;
END $$;
CREATE TRIGGER end_sessions AFTER UPDATE OF password_hash ON user_credential FOR EACH ROW EXECUTE FUNCTION end_sessions();
REVOKE ALL ON FUNCTION end_sessions() FROM PUBLIC;

-- 3. Rights: app_auth handles sign-in and nothing else. app_human and app_worker never see these tables.
CREATE POLICY sign_in ON app_user TO app_auth USING (true);
GRANT USAGE ON SCHEMA public TO app_auth;
GRANT SELECT ON app_user, user_credential, user_session, login_attempt TO app_auth;
GRANT INSERT ON user_session, login_attempt TO app_auth;
GRANT UPDATE (last_seen_at, revoked_at) ON user_session TO app_auth;
