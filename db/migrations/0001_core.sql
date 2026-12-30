-- AccountantAI: reference schema for the money-critical core. PostgreSQL 18.
-- Amounts are BIGINT millimes (1 TND = 1000 millimes). No floating point anywhere.
-- Two application roles: app_human (a signed-in person's request) and app_worker (AI and jobs).
-- app_worker can propose. It has no right to approve, post, sign or export.

CREATE EXTENSION IF NOT EXISTS btree_gist;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='app_human')  THEN CREATE ROLE app_human  NOLOGIN; END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='app_worker') THEN CREATE ROLE app_worker NOLOGIN; END IF;
END $$;

-- 1. Tenancy ---------------------------------------------------------------
CREATE TABLE firm (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), name text NOT NULL);

CREATE TABLE app_user (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id uuid NOT NULL REFERENCES firm,
  email text NOT NULL UNIQUE,
  role text NOT NULL CHECK (role IN ('owner','senior','assistant')),
  UNIQUE (firm_id, id));

CREATE TABLE company (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id uuid NOT NULL REFERENCES firm,
  name text NOT NULL,
  tax_id text NOT NULL,
  tax_profile jsonb NOT NULL DEFAULT '{}',
  UNIQUE (firm_id, id), UNIQUE (firm_id, tax_id));

CREATE TABLE company_access (
  firm_id uuid NOT NULL, company_id uuid NOT NULL, user_id uuid NOT NULL,
  PRIMARY KEY (company_id, user_id),
  FOREIGN KEY (firm_id, company_id) REFERENCES company (firm_id, id),
  FOREIGN KEY (firm_id, user_id)    REFERENCES app_user (firm_id, id));

-- 2. Reference data --------------------------------------------------------
CREATE TABLE account (
  firm_id uuid NOT NULL, company_id uuid NOT NULL, code text NOT NULL, label text NOT NULL,
  PRIMARY KEY (company_id, code),
  FOREIGN KEY (firm_id, company_id) REFERENCES company (firm_id, id));

-- A rate is valid for a period. Two active versions of one rule can never overlap.
CREATE TABLE tax_rule (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  code text NOT NULL,
  date_basis text NOT NULL CHECK (date_basis IN ('invoice_date','payment_date','payroll_month','period_end')),
  params jsonb NOT NULL,
  valid daterange NOT NULL CHECK (NOT isempty(valid)),
  source_ref text NOT NULL,
  status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','active','retired')),
  proposed_by uuid NOT NULL REFERENCES app_user,
  approved_by uuid REFERENCES app_user,
  CHECK (status <> 'active' OR approved_by IS NOT NULL),
  EXCLUDE USING gist (code WITH =, valid WITH &&) WHERE (status = 'active'));

-- 3. Documents and readings ------------------------------------------------
CREATE TABLE document (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id uuid NOT NULL, company_id uuid NOT NULL,
  sha256 text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
  storage_key text NOT NULL, media_type text NOT NULL, page_count int NOT NULL CHECK (page_count > 0),
  received_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (company_id, sha256), UNIQUE (company_id, id),
  FOREIGN KEY (firm_id, company_id) REFERENCES company (firm_id, id));

CREATE TABLE field_reading (          -- one row per field, per reader, per run. Append-only.
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  firm_id uuid NOT NULL, company_id uuid NOT NULL, document_id uuid NOT NULL,
  run_id uuid NOT NULL,
  reader text NOT NULL, reader_version text NOT NULL,
  field text NOT NULL, value text, raw_score real,
  page int, box int4range[2],         -- where on the page; NULL means no evidence
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (run_id, reader, field),
  FOREIGN KEY (firm_id, company_id) REFERENCES company (firm_id, id),
  FOREIGN KEY (company_id, document_id) REFERENCES document (company_id, id));

CREATE TABLE invoice (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id uuid NOT NULL, company_id uuid NOT NULL, document_id uuid NOT NULL,
  state text NOT NULL DEFAULT 'received' CHECK (state IN
    ('received','reading','held','ready','approved','exported','rejected','duplicate')),
  held_reasons text[] NOT NULL DEFAULT '{}',
  supplier_tax_id text, invoice_number text, invoice_date date,
  net bigint, vat bigint, stamp bigint, total bigint,
  version int NOT NULL DEFAULT 1,
  UNIQUE (company_id, id), UNIQUE (company_id, document_id),
  FOREIGN KEY (firm_id, company_id) REFERENCES company (firm_id, id),
  FOREIGN KEY (company_id, document_id) REFERENCES document (company_id, id),
  CHECK (state <> 'held' OR cardinality(held_reasons) > 0),
  CHECK (state NOT IN ('ready','approved','exported') OR
         (net IS NOT NULL AND vat IS NOT NULL AND stamp IS NOT NULL AND total IS NOT NULL
          AND supplier_tax_id IS NOT NULL AND invoice_number IS NOT NULL AND invoice_date IS NOT NULL
          AND net + vat + stamp = total)));
CREATE UNIQUE INDEX one_live_invoice ON invoice (company_id, supplier_tax_id, invoice_number)
  WHERE state IN ('ready','approved','exported');

CREATE TABLE invoice_transition (from_state text, to_state text, actor text, PRIMARY KEY (from_state,to_state,actor));
INSERT INTO invoice_transition VALUES
 ('received','reading','worker'), ('reading','held','worker'), ('reading','ready','worker'),
 ('reading','duplicate','worker'), ('held','ready','human'), ('held','rejected','human'),
 ('held','duplicate','human'), ('ready','held','human'), ('ready','approved','human'),
 ('ready','rejected','human'), ('duplicate','held','human'), ('held','reading','human'),
 ('approved','exported','human');

CREATE FUNCTION current_actor() RETURNS text LANGUAGE sql STABLE AS $$
  SELECT CASE WHEN current_user = 'app_worker' THEN 'worker' ELSE 'human' END $$;
CREATE FUNCTION ctx_user() RETURNS uuid LANGUAGE sql STABLE AS $$ SELECT nullif(current_setting('app.user_id',true),'')::uuid $$;
CREATE FUNCTION ctx_firm() RETURNS uuid LANGUAGE sql STABLE AS $$ SELECT nullif(current_setting('app.firm_id',true),'')::uuid $$;
CREATE FUNCTION ctx_company() RETURNS uuid LANGUAGE sql STABLE AS $$ SELECT nullif(current_setting('app.company_id',true),'')::uuid $$;

CREATE FUNCTION invoice_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.state <> OLD.state AND NOT EXISTS (SELECT 1 FROM invoice_transition
      WHERE from_state=OLD.state AND to_state=NEW.state AND actor=current_actor()) THEN
    RAISE EXCEPTION 'transition % -> % not allowed for %', OLD.state, NEW.state, current_actor();
  END IF;
  IF OLD.state IN ('approved','exported') AND
     (NEW.supplier_tax_id,NEW.invoice_number,NEW.invoice_date,NEW.net,NEW.vat,NEW.stamp,NEW.total,NEW.document_id)
     IS DISTINCT FROM
     (OLD.supplier_tax_id,OLD.invoice_number,OLD.invoice_date,OLD.net,OLD.vat,OLD.stamp,OLD.total,OLD.document_id) THEN
    RAISE EXCEPTION 'an approved invoice cannot change; reverse its entry instead';
  END IF;
  IF current_actor()='worker' AND OLD.state NOT IN ('received','reading') THEN
    RAISE EXCEPTION 'worker cannot touch an invoice in state %', OLD.state;
  END IF;
  NEW.version := OLD.version + 1;
  RETURN NEW;
END $$;
CREATE TRIGGER invoice_guard BEFORE UPDATE ON invoice FOR EACH ROW EXECUTE FUNCTION invoice_guard();

CREATE FUNCTION invoice_start() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN IF NEW.state <> 'received' THEN RAISE EXCEPTION 'an invoice starts as received'; END IF; RETURN NEW; END $$;
CREATE TRIGGER invoice_start BEFORE INSERT ON invoice FOR EACH ROW EXECUTE FUNCTION invoice_start();

CREATE TABLE proposal (               -- what the platform suggests, with reasons. Never the books.
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id uuid NOT NULL, company_id uuid NOT NULL, invoice_id uuid NOT NULL,
  lines jsonb NOT NULL, reasons jsonb NOT NULL, engine_versions jsonb NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (company_id, id),
  FOREIGN KEY (firm_id, company_id) REFERENCES company (firm_id, id),
  FOREIGN KEY (company_id, invoice_id) REFERENCES invoice (company_id, id));

-- 4. Books -----------------------------------------------------------------
CREATE TABLE journal_entry (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id uuid NOT NULL, company_id uuid NOT NULL,
  period date NOT NULL CHECK (extract(day FROM period) = 1),
  entry_date date NOT NULL, journal text NOT NULL, label text NOT NULL,
  invoice_id uuid, proposal_id uuid, reverses uuid,
  corrects uuid,                      -- the reversed entry that this one replaces
  approved_by uuid NOT NULL, approved_at timestamptz NOT NULL DEFAULT now(),
  txid xid8 NOT NULL DEFAULT pg_current_xact_id(),
  UNIQUE (company_id, id), UNIQUE (company_id, reverses), UNIQUE (company_id, corrects),
  CHECK (reverses IS NULL OR corrects IS NULL),
  CHECK (date_trunc('month', entry_date)::date = period),
  CHECK (reverses IS NULL OR reverses <> id),
  FOREIGN KEY (firm_id, company_id) REFERENCES company (firm_id, id),
  FOREIGN KEY (firm_id, approved_by) REFERENCES app_user (firm_id, id),
  FOREIGN KEY (company_id, invoice_id) REFERENCES invoice (company_id, id),
  FOREIGN KEY (company_id, proposal_id) REFERENCES proposal (company_id, id),
  FOREIGN KEY (company_id, reverses) REFERENCES journal_entry (company_id, id),
  FOREIGN KEY (company_id, corrects) REFERENCES journal_entry (company_id, id));
CREATE UNIQUE INDEX one_entry_per_invoice ON journal_entry (company_id, invoice_id)
  WHERE invoice_id IS NOT NULL AND reverses IS NULL AND corrects IS NULL;

CREATE TABLE journal_line (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  firm_id uuid NOT NULL, company_id uuid NOT NULL, entry_id uuid NOT NULL,
  account_code text NOT NULL,
  debit bigint NOT NULL DEFAULT 0 CHECK (debit >= 0),
  credit bigint NOT NULL DEFAULT 0 CHECK (credit >= 0),
  CHECK ((debit = 0) <> (credit = 0)),
  FOREIGN KEY (company_id, entry_id) REFERENCES journal_entry (company_id, id),
  FOREIGN KEY (company_id, account_code) REFERENCES account (company_id, code),
  FOREIGN KEY (firm_id, company_id) REFERENCES company (firm_id, id));

CREATE TABLE period_filed (           -- recorded by a person after they file. The month is then closed.
  firm_id uuid NOT NULL, company_id uuid NOT NULL, period date NOT NULL,
  receipt_ref text NOT NULL, filed_by uuid NOT NULL, recorded_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (company_id, period),
  FOREIGN KEY (firm_id, company_id) REFERENCES company (firm_id, id),
  FOREIGN KEY (firm_id, filed_by) REFERENCES app_user (firm_id, id));

CREATE FUNCTION entry_start() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=public AS $$
BEGIN
  PERFORM pg_advisory_xact_lock(hashtextextended(NEW.company_id::text||NEW.period::text,1));
  IF EXISTS (SELECT 1 FROM period_filed WHERE company_id=NEW.company_id AND period=NEW.period) THEN
    RAISE EXCEPTION 'month % is filed and closed', NEW.period; END IF;
  NEW.approved_at := now(); NEW.txid := pg_current_xact_id();
  RETURN NEW;
END $$;
CREATE TRIGGER entry_start BEFORE INSERT ON journal_entry FOR EACH ROW EXECUTE FUNCTION entry_start();

-- Lines can only be written in the same transaction as their entry.
CREATE FUNCTION line_start() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=public AS $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM journal_entry WHERE id=NEW.entry_id AND txid=pg_current_xact_id()) THEN
    RAISE EXCEPTION 'lines cannot be added to an existing entry'; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER line_start BEFORE INSERT ON journal_line FOR EACH ROW EXECUTE FUNCTION line_start();

-- Checked at commit: at least two lines, debits equal credits, a reversal mirrors its original,
-- and a correction only replaces an entry that was reversed.
CREATE FUNCTION entry_balanced() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=public AS $$
DECLARE eid uuid; n int; diff numeric; rev uuid; cor uuid;
BEGIN
  IF TG_TABLE_NAME='journal_entry' THEN eid := NEW.id; ELSE eid := NEW.entry_id; END IF;
  SELECT count(*), coalesce(sum(debit),0)-coalesce(sum(credit),0) INTO n, diff FROM journal_line WHERE entry_id=eid;
  IF n < 2 OR diff <> 0 THEN RAISE EXCEPTION 'entry % not balanced (lines %, difference %)', eid, n, diff; END IF;
  SELECT reverses, corrects INTO rev, cor FROM journal_entry WHERE id=eid;
  IF rev IS NOT NULL AND EXISTS (
     (SELECT account_code, debit, credit, count(*) FROM journal_line WHERE entry_id=eid GROUP BY 1,2,3
      EXCEPT SELECT account_code, credit, debit, count(*) FROM journal_line WHERE entry_id=rev GROUP BY 1,2,3)
     UNION ALL
     (SELECT account_code, credit, debit, count(*) FROM journal_line WHERE entry_id=rev GROUP BY 1,2,3
      EXCEPT SELECT account_code, debit, credit, count(*) FROM journal_line WHERE entry_id=eid GROUP BY 1,2,3)) THEN
    RAISE EXCEPTION 'a reversal must mirror the original entry'; END IF;
  IF cor IS NOT NULL AND NOT EXISTS (SELECT 1 FROM journal_entry WHERE reverses=cor) THEN
    RAISE EXCEPTION 'reverse the entry before correcting it'; END IF;
  RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER entry_balanced_e AFTER INSERT ON journal_entry DEFERRABLE INITIALLY DEFERRED
  FOR EACH ROW EXECUTE FUNCTION entry_balanced();
CREATE CONSTRAINT TRIGGER entry_balanced_l AFTER INSERT ON journal_line DEFERRABLE INITIALLY DEFERRED
  FOR EACH ROW EXECUTE FUNCTION entry_balanced();

-- An approved invoice always has its entry, in the same commit.
CREATE FUNCTION approved_has_entry() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=public AS $$
BEGIN
  IF NEW.state='approved' AND NOT EXISTS (SELECT 1 FROM journal_entry WHERE invoice_id=NEW.id) THEN
    RAISE EXCEPTION 'approved invoice % has no entry', NEW.id; END IF;
  RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER approved_has_entry AFTER UPDATE ON invoice DEFERRABLE INITIALLY DEFERRED
  FOR EACH ROW EXECUTE FUNCTION approved_has_entry();

CREATE FUNCTION entry_needs_approved_invoice() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=public AS $$
BEGIN
  IF NEW.invoice_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM invoice WHERE id=NEW.invoice_id AND state IN ('approved','exported')) THEN
    RAISE EXCEPTION 'invoice % is not approved', NEW.invoice_id; END IF;
  RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER entry_needs_approved_invoice AFTER INSERT ON journal_entry DEFERRABLE INITIALLY DEFERRED
  FOR EACH ROW EXECUTE FUNCTION entry_needs_approved_invoice();

-- 5. Final verification ----------------------------------------------------
CREATE TABLE sign_off (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id uuid NOT NULL, company_id uuid NOT NULL, period date NOT NULL CHECK (extract(day FROM period)=1),
  snapshot_sha256 text NOT NULL,
  signed_by uuid NOT NULL, signed_at timestamptz NOT NULL DEFAULT now(),
  voided_at timestamptz, void_reason text,
  FOREIGN KEY (firm_id, company_id) REFERENCES company (firm_id, id),
  FOREIGN KEY (firm_id, signed_by) REFERENCES app_user (firm_id, id));
CREATE UNIQUE INDEX one_live_signoff ON sign_off (company_id, period) WHERE voided_at IS NULL;

-- The fingerprint of everything the accountant saw for one company and month.
CREATE FUNCTION period_snapshot(c uuid, p date) RETURNS text LANGUAGE sql STABLE AS $$
  SELECT encode(digest(convert_to(coalesce(string_agg(l, E'\n' ORDER BY l COLLATE "C"),''),'UTF8'),'sha256'),'hex')
  FROM (SELECT concat_ws('|', e.id, e.entry_date, e.journal, j.id, j.account_code, j.debit, j.credit) AS l
        FROM journal_entry e JOIN journal_line j ON j.entry_id=e.id
        WHERE e.company_id=c AND e.period=p) s $$;

CREATE FUNCTION sign_guard() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=public AS $$
BEGIN
  PERFORM pg_advisory_xact_lock(hashtextextended(NEW.company_id::text||NEW.period::text,1));
  IF NOT EXISTS (SELECT 1 FROM app_user u WHERE u.id=NEW.signed_by AND u.role IN ('owner','senior')) THEN
    RAISE EXCEPTION 'only an owner or senior can sign'; END IF;
  IF EXISTS (SELECT 1 FROM invoice WHERE company_id=NEW.company_id AND state IN ('received','reading','held','ready')
             AND (invoice_date IS NULL OR invoice_date < (NEW.period + interval '1 month'))) THEN
    RAISE EXCEPTION 'open items remain for this month'; END IF;
  IF NEW.snapshot_sha256 <> period_snapshot(NEW.company_id, NEW.period) THEN
    RAISE EXCEPTION 'figures changed since the page was opened'; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER sign_guard BEFORE INSERT ON sign_off FOR EACH ROW EXECUTE FUNCTION sign_guard();

-- Any new entry in a signed month cancels the signature.
CREATE FUNCTION void_signoff() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=public AS $$
BEGIN
  PERFORM pg_advisory_xact_lock(hashtextextended(NEW.company_id::text||NEW.period::text,1));
  UPDATE sign_off SET voided_at=now(), void_reason='entry added: '||NEW.id
   WHERE company_id=NEW.company_id AND period=NEW.period AND voided_at IS NULL;
  RETURN NULL;
END $$;
CREATE TRIGGER void_signoff AFTER INSERT ON journal_entry FOR EACH ROW EXECUTE FUNCTION void_signoff();

CREATE FUNCTION filed_guard() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=public AS $$
BEGIN
  PERFORM pg_advisory_xact_lock(hashtextextended(NEW.company_id::text||NEW.period::text,1));
  IF NOT EXISTS (SELECT 1 FROM sign_off WHERE company_id=NEW.company_id AND period=NEW.period AND voided_at IS NULL) THEN
    RAISE EXCEPTION 'no valid signature for this month'; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER filed_guard BEFORE INSERT ON period_filed FOR EACH ROW EXECUTE FUNCTION filed_guard();

-- 6. Audit trail: append-only, one hash chain per company ------------------
CREATE TABLE audit_event (
  firm_id uuid NOT NULL, company_id uuid NOT NULL, seq bigint NOT NULL,
  at timestamptz NOT NULL, actor_kind text NOT NULL, actor text NOT NULL,
  action text NOT NULL, subject text NOT NULL, detail jsonb NOT NULL DEFAULT '{}',
  prev_hash text NOT NULL, hash text NOT NULL,
  PRIMARY KEY (company_id, seq),
  FOREIGN KEY (firm_id, company_id) REFERENCES company (firm_id, id));

CREATE FUNCTION audit_hash(prev text, c uuid, s bigint, t timestamptz, k text, a text, act text, sub text, d jsonb)
RETURNS text LANGUAGE sql IMMUTABLE AS $$
  SELECT encode(digest(convert_to(jsonb_build_array(prev,c,s,extract(epoch FROM t),k,a,act,sub,d)::text,'UTF8'),'sha256'),'hex') $$;

CREATE FUNCTION audit(p_action text, p_subject text, p_detail jsonb DEFAULT '{}') RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path=public AS $$
DECLARE c uuid := ctx_company(); f uuid := ctx_firm(); s bigint; prev text; t timestamptz := clock_timestamp();
        k text := CASE WHEN coalesce(nullif(current_setting('role'),'none'),session_user)='app_worker' THEN 'worker' ELSE 'human' END; a text;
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

CREATE FUNCTION audit_first_break(c uuid) RETURNS bigint LANGUAGE sql STABLE AS $$
  SELECT min(seq) FROM (
    SELECT *, lag(hash,1,'genesis') OVER (ORDER BY seq) AS expected_prev, row_number() OVER (ORDER BY seq) AS rn
    FROM audit_event WHERE company_id=c) x
  WHERE prev_hash<>expected_prev OR seq<>rn
     OR hash<>audit_hash(prev_hash,company_id,seq,at,actor_kind,actor,action,subject,detail) $$;

-- The database writes the key events itself, so application code cannot forget them.
CREATE FUNCTION audit_key_events() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=public AS $$
BEGIN
  IF TG_TABLE_NAME='invoice' THEN
    IF NEW.state<>OLD.state THEN PERFORM audit('invoice.'||NEW.state, NEW.id::text,
      jsonb_build_object('from',OLD.state,'held_reasons',NEW.held_reasons,'version',NEW.version)); END IF;
  ELSIF TG_TABLE_NAME='journal_entry' THEN PERFORM audit('entry.posted', NEW.id::text, jsonb_build_object('invoice',NEW.invoice_id,'reverses',NEW.reverses,'corrects',NEW.corrects));
  ELSIF TG_TABLE_NAME='sign_off' AND TG_OP='INSERT' THEN PERFORM audit('period.signed', NEW.period::text, jsonb_build_object('snapshot',NEW.snapshot_sha256));
  ELSIF TG_TABLE_NAME='sign_off' THEN PERFORM audit('period.signature_voided', NEW.period::text, jsonb_build_object('reason',NEW.void_reason));
  ELSE PERFORM audit('period.filed', NEW.period::text, jsonb_build_object('receipt',NEW.receipt_ref));
  END IF;
  RETURN NULL;
END $$;
CREATE TRIGGER zz_audit AFTER UPDATE ON invoice FOR EACH ROW EXECUTE FUNCTION audit_key_events();
CREATE TRIGGER aa_audit AFTER INSERT ON journal_entry FOR EACH ROW EXECUTE FUNCTION audit_key_events();
CREATE TRIGGER zz_audit AFTER INSERT OR UPDATE ON sign_off FOR EACH ROW EXECUTE FUNCTION audit_key_events();
CREATE TRIGGER zz_audit AFTER INSERT ON period_filed FOR EACH ROW EXECUTE FUNCTION audit_key_events();

CREATE FUNCTION no_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION '% is append-only', TG_TABLE_NAME; END $$;
CREATE TRIGGER ro BEFORE UPDATE OR DELETE ON audit_event   FOR EACH ROW EXECUTE FUNCTION no_change();
CREATE TRIGGER ro BEFORE UPDATE OR DELETE ON journal_entry FOR EACH ROW EXECUTE FUNCTION no_change();
CREATE TRIGGER ro BEFORE UPDATE OR DELETE ON journal_line  FOR EACH ROW EXECUTE FUNCTION no_change();
CREATE TRIGGER ro BEFORE UPDATE OR DELETE ON period_filed  FOR EACH ROW EXECUTE FUNCTION no_change();
CREATE TRIGGER ro BEFORE UPDATE OR DELETE ON field_reading FOR EACH ROW EXECUTE FUNCTION no_change();

-- 7. Isolation: every row is visible only inside its own firm and company ---
DO $$ DECLARE t text; BEGIN
  FOREACH t IN ARRAY ARRAY['account','document','field_reading','invoice','proposal','journal_entry','journal_line','sign_off','period_filed','audit_event'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('CREATE POLICY one_company ON %I USING (firm_id=ctx_firm() AND company_id=ctx_company())
                    WITH CHECK (firm_id=ctx_firm() AND company_id=ctx_company())', t);
  END LOOP;
END $$;
ALTER TABLE company ENABLE ROW LEVEL SECURITY;
CREATE POLICY my_companies ON company USING (firm_id=ctx_firm() AND (
  current_user='app_worker' AND id=ctx_company()
  OR EXISTS (SELECT 1 FROM company_access a WHERE a.company_id=company.id AND a.user_id=ctx_user())));
-- A person's request must also hold access to the company it names.
DO $$ DECLARE t text; BEGIN
  FOREACH t IN ARRAY ARRAY['account','document','field_reading','invoice','proposal','journal_entry','journal_line','sign_off','period_filed','audit_event'] LOOP
    EXECUTE format('CREATE POLICY has_access ON %I AS RESTRICTIVE TO app_human USING (
      EXISTS (SELECT 1 FROM company_access a WHERE a.company_id=ctx_company() AND a.user_id=ctx_user()))', t);
  END LOOP;
END $$;

-- The person who approves or signs is the person signed in, not a value the client sends.
CREATE POLICY own_name_entry ON journal_entry AS RESTRICTIVE FOR INSERT TO app_human WITH CHECK (approved_by=ctx_user());
CREATE POLICY own_name_filed ON period_filed AS RESTRICTIVE FOR INSERT TO app_human WITH CHECK (filed_by=ctx_user());
CREATE POLICY own_name_sign  ON sign_off      AS RESTRICTIVE FOR INSERT TO app_human WITH CHECK (signed_by=ctx_user());

-- 8. Rights ----------------------------------------------------------------
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO app_human, app_worker;
GRANT EXECUTE ON FUNCTION current_actor(), ctx_user(), ctx_firm(), ctx_company(), audit(text,text,jsonb),
  digest(bytea,text), gen_random_uuid() TO app_human, app_worker;
GRANT EXECUTE ON FUNCTION period_snapshot(uuid,date), audit_first_break(uuid),
  audit_hash(text,uuid,bigint,timestamptz,text,text,text,text,jsonb) TO app_human;
GRANT SELECT ON company, account, document, field_reading, invoice, proposal, tax_rule, invoice_transition TO app_human, app_worker;
GRANT SELECT ON company_access, app_user, journal_entry, journal_line, sign_off, period_filed, audit_event TO app_human;
GRANT INSERT ON document, invoice TO app_human, app_worker;
GRANT INSERT ON field_reading, proposal TO app_worker;
GRANT UPDATE (state, held_reasons, supplier_tax_id, invoice_number, invoice_date, net, vat, stamp, total) ON invoice TO app_human, app_worker;
GRANT INSERT ON journal_entry, journal_line, sign_off, period_filed TO app_human;
