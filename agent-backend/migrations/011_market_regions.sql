-- Existing identifiers stay valid for receipts, manual entries and foreign keys.
ALTER TABLE market_rule
    ADD COLUMN label text,
    ADD COLUMN sort integer NOT NULL DEFAULT 0,
    ADD COLUMN archived boolean NOT NULL DEFAULT false,
    ADD COLUMN price_version integer;

UPDATE market_rule SET label=region, price_version=version;
UPDATE market_rule AS rule SET label=seed.label, sort=seed.sort
FROM (VALUES
    ('CN_MAINLAND','中国大陆',10),
    ('NORTH_AMERICA','北美',20),
    ('EUROPE','欧洲',30),
    ('APAC_EX_CN','亚太（不含中国大陆）',40)
) AS seed(region,label,sort)
WHERE rule.region=seed.region;

ALTER TABLE market_rule ALTER COLUMN label SET NOT NULL,
    ALTER COLUMN price_version SET DEFAULT 1, ALTER COLUMN price_version SET NOT NULL;

-- History is read by product revision and region.
CREATE INDEX IF NOT EXISTS observation_region_history
    ON observation(sku,model_revision,region,id DESC);

CREATE TABLE worker_heartbeat (
    worker_id uuid PRIMARY KEY,
    queue_only boolean NOT NULL,
    token_budget bigint,
    max_followups integer NOT NULL,
    refresh_lead_minutes integer NOT NULL,
    last_seen timestamptz NOT NULL DEFAULT clock_timestamp()
);
