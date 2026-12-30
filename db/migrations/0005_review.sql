-- What a person sees and decides: page pictures, corrections, rejections, and what the platform remembers from them.

-- 1. Page pictures ----------------------------------------------------------
-- Made by the worker that opens the file, so that the API never opens an uploaded file and never sends it to a browser.
CREATE TABLE document_page (
  firm_id uuid NOT NULL, company_id uuid NOT NULL, document_id uuid NOT NULL,
  page int NOT NULL CHECK (page BETWEEN 0 AND 4),       -- the same numbers as field_reading.page
  width int NOT NULL CHECK (width > 0), height int NOT NULL CHECK (height > 0),
  jpeg bytea NOT NULL CHECK (octet_length(jpeg) <= 10485760),
  PRIMARY KEY (document_id, page),
  FOREIGN KEY (firm_id, company_id) REFERENCES company (firm_id, id),
  FOREIGN KEY (company_id, document_id) REFERENCES document (company_id, id));

-- 2. Corrections ------------------------------------------------------------
-- One row each time a person settles or corrects an invoice. The last one of a run replaces the platform's own suggestion.
CREATE TABLE review (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  firm_id uuid NOT NULL, company_id uuid NOT NULL, invoice_id uuid NOT NULL,
  run_id uuid NOT NULL,                 -- the reading it corrects. A new reading makes it out of date
  reviewed_by uuid NOT NULL, reviewed_at timestamptz NOT NULL DEFAULT now(),
  typed jsonb NOT NULL,                 -- every value as the person left it
  changes jsonb NOT NULL,               -- {field: {read, kept}} for each value that differs from what was read
  confirmed text[] NOT NULL,            -- warnings that the person accepted by name
  lines jsonb NOT NULL CHECK (jsonb_typeof(lines) = 'array' AND jsonb_array_length(lines) >= 2),
  withholding jsonb NOT NULL, reasons jsonb NOT NULL, engine_versions jsonb NOT NULL,
  FOREIGN KEY (firm_id, company_id) REFERENCES company (firm_id, id),
  FOREIGN KEY (firm_id, reviewed_by) REFERENCES app_user (firm_id, id),
  FOREIGN KEY (company_id, invoice_id) REFERENCES invoice (company_id, id));
CREATE INDEX review_run ON review (run_id, id);

CREATE TRIGGER ro BEFORE UPDATE OR DELETE ON document_page FOR EACH ROW EXECUTE FUNCTION no_change();
CREATE TRIGGER ro BEFORE UPDATE OR DELETE ON review FOR EACH ROW EXECUTE FUNCTION no_change();

-- 3. Rejections ---------------------------------------------------------------
ALTER TABLE invoice ADD COLUMN rejected_for text, ADD COLUMN reject_note text CHECK (length(reject_note) <= 500);
GRANT UPDATE (rejected_for, reject_note) ON invoice TO app_human;
-- A rejection by mistake must not lose an invoice, because the same file cannot be sent twice.
INSERT INTO invoice_transition VALUES ('rejected','held','human');

-- 4. What the platform remembers from a person ----------------------------------
-- past_purchase now also receives each approved invoice, with the invoice's identifier as `ref`.
ALTER TABLE supplier ADD COLUMN usual_account text,     -- set when a person asks to always use this account
  ADD FOREIGN KEY (company_id, usual_account) REFERENCES account (company_id, code);
GRANT INSERT (firm_id, company_id, tax_id, name, withholding_kind), UPDATE (usual_account) ON supplier TO app_human;
GRANT INSERT ON past_purchase TO app_human;

-- 5. Isolation and rights ---------------------------------------------------------
DO $$ DECLARE t text; BEGIN
  FOREACH t IN ARRAY ARRAY['document_page','review'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('CREATE POLICY one_company ON %I USING (firm_id=ctx_firm() AND company_id=ctx_company())
                    WITH CHECK (firm_id=ctx_firm() AND company_id=ctx_company())', t);
    EXECUTE format('CREATE POLICY has_access ON %I AS RESTRICTIVE TO app_human USING (
      EXISTS (SELECT 1 FROM company_access a WHERE a.company_id=ctx_company() AND a.user_id=ctx_user()))', t);
    EXECUTE format('GRANT SELECT ON %I TO app_human', t);
  END LOOP;
END $$;
CREATE POLICY own_name_review ON review AS RESTRICTIVE FOR INSERT TO app_human WITH CHECK (reviewed_by=ctx_user());
GRANT INSERT ON review TO app_human;
GRANT SELECT, INSERT ON document_page TO app_worker;    -- SELECT is needed to skip a page that is already there
