-- Uploads, the steps that take an invoice from upload to checked, and what the checks compare it with.

-- 1. Documents and readings -------------------------------------------------
-- The API stores a file without opening it. The page count is filled in by the worker that opens it.
ALTER TABLE document ALTER COLUMN page_count DROP NOT NULL,
  ADD COLUMN original_name text NOT NULL DEFAULT '' CHECK (length(original_name) <= 200);
GRANT UPDATE (page_count) ON document TO app_worker;

-- The text as the reader saw it, kept even when it gives no certain value. `box` is in ten-thousandths of the page.
ALTER TABLE field_reading ADD COLUMN seen text;

ALTER TABLE invoice ADD COLUMN duplicate_of uuid,
  ADD FOREIGN KEY (company_id, duplicate_of) REFERENCES invoice (company_id, id),
  ADD CHECK (duplicate_of <> id);
GRANT UPDATE (duplicate_of) ON invoice TO app_human, app_worker;

-- 2. What each company already knows about its suppliers ---------------------
CREATE TABLE supplier (
  firm_id uuid NOT NULL, company_id uuid NOT NULL, tax_id text NOT NULL, name text NOT NULL,
  withholding_kind text,              -- NULL: a person decides
  vat_rule text,                      -- a VAT rule that applies to this supplier only, such as vat.lawyer
  PRIMARY KEY (company_id, tax_id),
  FOREIGN KEY (firm_id, company_id) REFERENCES company (firm_id, id));

CREATE TABLE past_purchase (          -- booked before the platform was used
  firm_id uuid NOT NULL, company_id uuid NOT NULL, supplier_tax_id text NOT NULL, ref text NOT NULL,
  account_code text NOT NULL, net bigint NOT NULL CHECK (net > 0),
  PRIMARY KEY (company_id, supplier_tax_id, ref),
  FOREIGN KEY (firm_id, company_id) REFERENCES company (firm_id, id),
  FOREIGN KEY (company_id, supplier_tax_id) REFERENCES supplier (company_id, tax_id),
  FOREIGN KEY (company_id, account_code) REFERENCES account (company_id, code));

-- 3. Jobs --------------------------------------------------------------------
-- One row per step of one run over one invoice. A step saves its result and requests the next step in one transaction.
CREATE TABLE workflow_job (
  id int GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  firm_id uuid NOT NULL, company_id uuid NOT NULL, invoice_id uuid NOT NULL,
  run_id uuid NOT NULL,
  step text NOT NULL CHECK (step IN ('open','read_a','read_b','check')),
  state text NOT NULL DEFAULT 'waiting' CHECK (state IN ('waiting','running','done','failed')),
  attempts int NOT NULL DEFAULT 0,
  run_after timestamptz NOT NULL DEFAULT now(),
  finished_at timestamptz,
  error text, result jsonb,
  UNIQUE (run_id, step),
  FOREIGN KEY (firm_id, company_id) REFERENCES company (firm_id, id),
  FOREIGN KEY (company_id, invoice_id) REFERENCES invoice (company_id, id));
CREATE INDEX workflow_job_open ON workflow_job (id) WHERE state IN ('waiting','running');
CREATE INDEX workflow_job_invoice ON workflow_job (invoice_id, id);

-- Gives the oldest due job to the calling worker, which holds an advisory lock on it until it finishes.
-- If that worker dies, its connection closes, the lock disappears and the job can be claimed again.
-- This is the only thing a worker can see outside one company, and it holds identifiers only.
CREATE FUNCTION claim_job(p_steps text[])
RETURNS TABLE (id int, firm_id uuid, company_id uuid, invoice_id uuid, run_id uuid, step text, attempts int)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=public, pg_temp AS $$
#variable_conflict use_column
DECLARE j int;
BEGIN
  FOR j IN SELECT w.id FROM workflow_job w WHERE w.state IN ('waiting','running') AND w.step = ANY (p_steps)
           AND w.run_after <= clock_timestamp() ORDER BY w.id LOOP
    CONTINUE WHEN NOT pg_try_advisory_lock(4, j);
    RETURN QUERY UPDATE workflow_job w SET state='running', attempts=w.attempts+1
      WHERE w.id=j AND w.state IN ('waiting','running') AND w.run_after <= clock_timestamp()
      RETURNING w.id, w.firm_id, w.company_id, w.invoice_id, w.run_id, w.step, w.attempts;
    IF FOUND THEN RETURN; END IF;
    PERFORM pg_advisory_unlock(4, j);       -- another worker finished it in the meantime
  END LOOP;
END $$;
REVOKE ALL ON FUNCTION claim_job(text[]) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION claim_job(text[]) TO app_worker;

-- 4. Isolation and rights -----------------------------------------------------
DO $$ DECLARE t text; BEGIN
  FOREACH t IN ARRAY ARRAY['supplier','past_purchase','workflow_job'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('CREATE POLICY one_company ON %I USING (firm_id=ctx_firm() AND company_id=ctx_company())
                    WITH CHECK (firm_id=ctx_firm() AND company_id=ctx_company())', t);
    EXECUTE format('CREATE POLICY has_access ON %I AS RESTRICTIVE TO app_human USING (
      EXISTS (SELECT 1 FROM company_access a WHERE a.company_id=ctx_company() AND a.user_id=ctx_user()))', t);
    EXECUTE format('GRANT SELECT ON %I TO app_human, app_worker', t);
  END LOOP;
END $$;
-- A person can only ask for a new run from the start, never write a result.
GRANT INSERT (firm_id, company_id, invoice_id, run_id, step) ON workflow_job TO app_human, app_worker;
CREATE POLICY start_only ON workflow_job AS RESTRICTIVE FOR INSERT TO app_human WITH CHECK (step='open');
GRANT UPDATE (state, run_after, finished_at, error, result) ON workflow_job TO app_worker;
