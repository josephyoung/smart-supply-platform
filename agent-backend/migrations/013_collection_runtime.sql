-- A pause stops future timer scans. Explicit requests and in-flight work remain independent.
CREATE TABLE collection_settings (
    id boolean PRIMARY KEY DEFAULT true CHECK(id),
    scheduler_enabled boolean NOT NULL DEFAULT true,
    token_budget bigint CHECK(token_budget > 0),
    version integer NOT NULL DEFAULT 1
);
INSERT INTO collection_settings DEFAULT VALUES;
CREATE TRIGGER track AFTER UPDATE ON collection_settings FOR EACH ROW EXECUTE FUNCTION track_changes();

-- One receipt per physical invocation group, including work cancelled during a model call.
CREATE TABLE pi_meter (
    meter_id uuid PRIMARY KEY,
    day date NOT NULL,
    meter jsonb NOT NULL
);
CREATE INDEX pi_meter_day ON pi_meter(day);
