-- The question to the LLM as its own step, and the suggested entry of each run.

ALTER TABLE workflow_job DROP CONSTRAINT workflow_job_step_check,
  ADD CONSTRAINT workflow_job_step_check CHECK (step IN ('open','read_a','read_b','interpret','check'));

-- Nothing wrote to this table before, so it is empty.
ALTER TABLE proposal
  ADD COLUMN run_id uuid NOT NULL UNIQUE,
  ADD COLUMN withholding jsonb NOT NULL,        -- as if paid in full on the day of the run
  ADD CHECK (jsonb_typeof(lines) = 'array' AND jsonb_array_length(lines) >= 2);
CREATE TRIGGER ro BEFORE UPDATE OR DELETE ON proposal FOR EACH ROW EXECUTE FUNCTION no_change();
