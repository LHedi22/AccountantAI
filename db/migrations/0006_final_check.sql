-- The end of the month: undoing an approval, the random check, the signature and the export.

-- 1. Undoing an approval ------------------------------------------------------
-- The entry stays in the books. A mirror entry cancels it, and the invoice goes back to a person.
ALTER TABLE journal_entry ADD COLUMN reason text CHECK (length(reason) BETWEEN 1 AND 500),
  ADD CHECK (reason IS NULL OR reverses IS NOT NULL);
INSERT INTO invoice_transition VALUES ('approved','held','human'), ('exported','held','human');

CREATE FUNCTION may_sign(u uuid) RETURNS boolean LANGUAGE sql STABLE AS $$
  SELECT EXISTS (SELECT 1 FROM app_user WHERE id=u AND role IN ('owner','senior')) $$;

CREATE OR REPLACE FUNCTION entry_start() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=public, pg_temp AS $$
DECLARE old journal_entry;
BEGIN
  PERFORM pg_advisory_xact_lock(hashtextextended(NEW.company_id::text||NEW.period::text,1));
  IF EXISTS (SELECT 1 FROM period_filed WHERE company_id=NEW.company_id AND period=NEW.period) THEN
    RAISE EXCEPTION 'month % is filed and closed', NEW.period; END IF;
  IF NEW.reverses IS NOT NULL OR NEW.corrects IS NOT NULL THEN
    SELECT * INTO old FROM journal_entry WHERE company_id=NEW.company_id AND id=coalesce(NEW.reverses, NEW.corrects);
    IF old.invoice_id IS DISTINCT FROM NEW.invoice_id THEN RAISE EXCEPTION 'this entry belongs to another invoice'; END IF;
    IF old.reverses IS NOT NULL THEN RAISE EXCEPTION 'a reversal cannot itself be reversed or corrected'; END IF;
    IF NEW.reverses IS NOT NULL AND NOT may_sign(NEW.approved_by) THEN
      RAISE EXCEPTION 'only an owner or senior can reverse an entry'; END IF;
  END IF;
  NEW.approved_at := now(); NEW.txid := pg_current_xact_id();
  RETURN NEW;
END $$;

-- Which entry of an invoice counts: neither a reversal nor reversed.
CREATE FUNCTION live_entry(c uuid, i uuid) RETURNS SETOF uuid LANGUAGE sql STABLE AS $$
  SELECT e.id FROM journal_entry e WHERE e.company_id=c AND e.invoice_id=i AND e.reverses IS NULL
    AND NOT EXISTS (SELECT 1 FROM journal_entry r WHERE r.company_id=c AND r.reverses=e.id) $$;

-- At commit, an approved invoice has exactly one entry that counts, and any other invoice has none.
-- Before, a reversed entry was enough to approve again.
CREATE FUNCTION books_match(c uuid, i uuid) RETURNS void LANGUAGE plpgsql AS $$
DECLARE s text; n int; e uuid;
BEGIN
  SELECT state INTO s FROM invoice WHERE company_id=c AND id=i;
  SELECT count(*) INTO n FROM live_entry(c, i);
  IF s IN ('approved','exported') AND n = 0 THEN RAISE EXCEPTION 'approved invoice % has no entry', i; END IF;
  IF n > 1 THEN RAISE EXCEPTION 'invoice % has two entries', i; END IF;
  IF s NOT IN ('approved','exported') AND n > 0 THEN RAISE EXCEPTION 'invoice % is not approved', i; END IF;
  IF s = 'exported' AND NOT EXISTS (SELECT 1 FROM export_entry WHERE company_id=c AND entry_id IN (SELECT live_entry(c, i))) THEN
    RAISE EXCEPTION 'invoice % was not exported', i; END IF;
END $$;
CREATE OR REPLACE FUNCTION approved_has_entry() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=public, pg_temp AS $$
BEGIN PERFORM books_match(NEW.company_id, NEW.id); RETURN NULL; END $$;
CREATE OR REPLACE FUNCTION entry_needs_approved_invoice() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=public, pg_temp AS $$
BEGIN
  IF NEW.invoice_id IS NOT NULL THEN PERFORM books_match(NEW.company_id, NEW.invoice_id); END IF;
  RETURN NULL;
END $$;

-- What was learned from an approval by mistake is forgotten with it. If the account was also set as the usual one, nothing
-- is assumed any more, until a person asks for it again.
CREATE FUNCTION forget_reversed() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=public, pg_temp AS $$
DECLARE past past_purchase; r review;
BEGIN
  DELETE FROM past_purchase WHERE company_id=NEW.company_id AND ref=NEW.invoice_id::text RETURNING * INTO past;
  SELECT * INTO r FROM review WHERE company_id=NEW.company_id AND invoice_id=NEW.invoice_id ORDER BY id DESC LIMIT 1;
  IF past.ref IS NOT NULL AND (r.typed->>'always')::boolean THEN
    UPDATE supplier SET usual_account=NULL WHERE company_id=NEW.company_id AND tax_id=past.supplier_tax_id AND usual_account=past.account_code;
  END IF;
  RETURN NULL;
END $$;
CREATE TRIGGER forget_reversed AFTER INSERT ON journal_entry FOR EACH ROW WHEN (NEW.reverses IS NOT NULL) EXECUTE FUNCTION forget_reversed();

-- 2. What is signed -------------------------------------------------------------
-- The fingerprint now also covers the invoices that were set aside, because the page shows them too.
-- One without a date could belong to any month, so it counts in each.
CREATE OR REPLACE FUNCTION period_snapshot(c uuid, p date) RETURNS text LANGUAGE sql STABLE AS $$
  SELECT encode(digest(convert_to(coalesce(string_agg(l, E'\n' ORDER BY l COLLATE "C"),''),'UTF8'),'sha256'),'hex')
  FROM (SELECT concat_ws('|', e.id, e.entry_date, e.journal, j.id, j.account_code, j.debit, j.credit) AS l
        FROM journal_entry e JOIN journal_line j ON j.entry_id=e.id
        WHERE e.company_id=c AND e.period=p
        UNION ALL
        SELECT concat_ws('|', 'aside', i.id, i.state, i.rejected_for) FROM invoice i
        WHERE i.company_id=c AND i.state IN ('rejected','duplicate')
          AND (i.invoice_date IS NULL OR date_trunc('month', i.invoice_date)::date=p)) s $$;

-- Approved invoices to look at once more before signing: at least 3, or 1 in 10. The fingerprint decides which ones,
-- so nobody chooses them, reloading the page does not change them, and new figures give a new choice.
CREATE FUNCTION period_sample(c uuid, p date) RETURNS SETOF uuid LANGUAGE sql STABLE AS $$
  SELECT invoice_id FROM (
    SELECT e.invoice_id, count(*) OVER () AS n,
           row_number() OVER (ORDER BY digest(convert_to(s.snap||e.invoice_id,'UTF8'),'sha256')) AS place
    FROM journal_entry e CROSS JOIN (SELECT period_snapshot(c, p) AS snap) s
    WHERE e.company_id=c AND e.period=p AND e.invoice_id IS NOT NULL AND e.id IN (SELECT live_entry(c, e.invoice_id))) x
  WHERE place <= greatest(3, (n + 9) / 10) $$;

CREATE TABLE sample_check (           -- a person compared the page with the posted entry
  firm_id uuid NOT NULL, company_id uuid NOT NULL, period date NOT NULL,
  snapshot_sha256 text NOT NULL, invoice_id uuid NOT NULL,
  checked_by uuid NOT NULL, checked_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (company_id, period, snapshot_sha256, invoice_id, checked_by),
  FOREIGN KEY (firm_id, company_id) REFERENCES company (firm_id, id),
  FOREIGN KEY (firm_id, checked_by) REFERENCES app_user (firm_id, id),
  FOREIGN KEY (company_id, invoice_id) REFERENCES invoice (company_id, id));

CREATE FUNCTION sample_guard() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=public, pg_temp AS $$
BEGIN
  PERFORM pg_advisory_xact_lock(hashtextextended(NEW.company_id::text||NEW.period::text,1));
  IF NOT may_sign(NEW.checked_by) THEN RAISE EXCEPTION 'only an owner or senior can sign'; END IF;
  IF NEW.snapshot_sha256 <> period_snapshot(NEW.company_id, NEW.period) THEN
    RAISE EXCEPTION 'figures changed since the page was opened'; END IF;
  IF NEW.invoice_id NOT IN (SELECT period_sample(NEW.company_id, NEW.period)) THEN
    RAISE EXCEPTION 'this invoice is not in the sample'; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER sample_guard BEFORE INSERT ON sample_check FOR EACH ROW EXECUTE FUNCTION sample_guard();

CREATE OR REPLACE FUNCTION sign_guard() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=public, pg_temp AS $$
BEGIN
  PERFORM pg_advisory_xact_lock(hashtextextended(NEW.company_id::text||NEW.period::text,1));
  IF NOT may_sign(NEW.signed_by) THEN RAISE EXCEPTION 'only an owner or senior can sign'; END IF;
  IF EXISTS (SELECT 1 FROM invoice WHERE company_id=NEW.company_id AND state IN ('received','reading','held','ready')
             AND (invoice_date IS NULL OR invoice_date < (NEW.period + interval '1 month'))) THEN
    RAISE EXCEPTION 'open items remain for this month'; END IF;
  IF NEW.snapshot_sha256 <> period_snapshot(NEW.company_id, NEW.period) THEN
    RAISE EXCEPTION 'figures changed since the page was opened'; END IF;
  IF EXISTS (SELECT period_sample(NEW.company_id, NEW.period) EXCEPT SELECT invoice_id FROM sample_check
             WHERE company_id=NEW.company_id AND period=NEW.period AND snapshot_sha256=NEW.snapshot_sha256 AND checked_by=NEW.signed_by) THEN
    RAISE EXCEPTION 'the sample was not checked by the person who signs'; END IF;
  RETURN NEW;
END $$;

ALTER TABLE sign_off ADD COLUMN voided_by uuid, ADD UNIQUE (company_id, id),
  ADD FOREIGN KEY (company_id, voided_by) REFERENCES journal_entry (company_id, id);     -- the entry that cancelled it
CREATE OR REPLACE FUNCTION void_signoff() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=public, pg_temp AS $$
BEGIN
  PERFORM pg_advisory_xact_lock(hashtextextended(NEW.company_id::text||NEW.period::text,1));
  UPDATE sign_off SET voided_at=now(), void_reason='entry added: '||NEW.id, voided_by=NEW.id
   WHERE company_id=NEW.company_id AND period=NEW.period AND voided_at IS NULL;
  RETURN NULL;
END $$;

-- 3. Export ----------------------------------------------------------------------
-- A batch holds the entries of a signed month that no earlier batch holds. The file is kept, so it can be fetched again unchanged.
ALTER TABLE journal_entry ADD UNIQUE (company_id, period, id);
CREATE TABLE export_batch (
  firm_id uuid NOT NULL, company_id uuid NOT NULL, period date NOT NULL,
  batch int NOT NULL CHECK (batch > 0),
  sign_off_id uuid NOT NULL,            -- filled in by the database
  content bytea NOT NULL, sha256 text NOT NULL,
  created_by uuid NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (company_id, period, batch),
  CHECK (sha256 = encode(sha256(content),'hex')),
  FOREIGN KEY (firm_id, company_id) REFERENCES company (firm_id, id),
  FOREIGN KEY (firm_id, created_by) REFERENCES app_user (firm_id, id),
  FOREIGN KEY (company_id, sign_off_id) REFERENCES sign_off (company_id, id));
CREATE TABLE export_entry (
  firm_id uuid NOT NULL, company_id uuid NOT NULL, period date NOT NULL, batch int NOT NULL,
  entry_id uuid NOT NULL,
  number int NOT NULL CHECK (number > 0),   -- counts through the month, and never changes
  PRIMARY KEY (company_id, entry_id), UNIQUE (company_id, period, number),
  FOREIGN KEY (firm_id, company_id) REFERENCES company (firm_id, id),
  FOREIGN KEY (company_id, period, batch) REFERENCES export_batch (company_id, period, batch),
  FOREIGN KEY (company_id, period, entry_id) REFERENCES journal_entry (company_id, period, id));

CREATE FUNCTION export_guard() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=public, pg_temp AS $$
BEGIN
  PERFORM pg_advisory_xact_lock(hashtextextended(NEW.company_id::text||NEW.period::text,1));
  IF NOT may_sign(NEW.created_by) THEN RAISE EXCEPTION 'only an owner or senior can export'; END IF;
  SELECT id INTO NEW.sign_off_id FROM sign_off WHERE company_id=NEW.company_id AND period=NEW.period AND voided_at IS NULL;
  IF NEW.sign_off_id IS NULL THEN RAISE EXCEPTION 'no valid signature for this month'; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER export_guard BEFORE INSERT ON export_batch FOR EACH ROW EXECUTE FUNCTION export_guard();

-- 4. Audit, isolation and rights ---------------------------------------------------
CREATE FUNCTION audit_final_check() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=public, pg_temp AS $$
BEGIN
  IF TG_TABLE_NAME='sample_check' THEN
    PERFORM audit('sample.checked', NEW.invoice_id::text, jsonb_build_object('period',NEW.period,'snapshot',NEW.snapshot_sha256));
  ELSE
    PERFORM audit('period.exported', NEW.period::text, jsonb_build_object('batch',NEW.batch,'sha256',NEW.sha256));
  END IF;
  RETURN NULL;
END $$;
DO $$ DECLARE t text; BEGIN
  FOREACH t IN ARRAY ARRAY['sample_check','export_batch','export_entry'] LOOP
    EXECUTE format('CREATE TRIGGER ro BEFORE UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION no_change()', t);
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('CREATE POLICY one_company ON %I USING (firm_id=ctx_firm() AND company_id=ctx_company())
                    WITH CHECK (firm_id=ctx_firm() AND company_id=ctx_company())', t);
    EXECUTE format('CREATE POLICY has_access ON %I AS RESTRICTIVE TO app_human USING (
      EXISTS (SELECT 1 FROM company_access a WHERE a.company_id=ctx_company() AND a.user_id=ctx_user()))', t);
    EXECUTE format('GRANT SELECT, INSERT ON %I TO app_human', t);
  END LOOP;
END $$;
CREATE TRIGGER zz_audit AFTER INSERT ON sample_check FOR EACH ROW EXECUTE FUNCTION audit_final_check();
CREATE TRIGGER zz_audit AFTER INSERT ON export_batch FOR EACH ROW EXECUTE FUNCTION audit_final_check();
CREATE POLICY own_name_sample ON sample_check AS RESTRICTIVE FOR INSERT TO app_human WITH CHECK (checked_by=ctx_user());
CREATE POLICY own_name_export ON export_batch AS RESTRICTIVE FOR INSERT TO app_human WITH CHECK (created_by=ctx_user());

REVOKE ALL ON FUNCTION may_sign(uuid), live_entry(uuid,uuid), books_match(uuid,uuid), forget_reversed(), period_sample(uuid,date),
  sample_guard(), export_guard(), audit_final_check() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION live_entry(uuid,uuid), period_sample(uuid,date) TO app_human;
