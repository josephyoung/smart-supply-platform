-- A historic scan and an explicit retry must never absorb a live timer tick.
ALTER TABLE run ADD COLUMN news_retry_of uuid REFERENCES run(id)
    CHECK (news_retry_of IS NULL OR kind='news');
-- NULL preserves legacy rows. Track ownership separately from the editable alt text.
ALTER TABLE article ADD COLUMN cover_origin text;

DROP INDEX active_job;
CREATE UNIQUE INDEX active_job ON run(
    kind,target,coalesce(sku,''),version,preview,prompt_version,
    md5(coalesce(prompt_override,'')),coalesce(news_backfill_days,0),
    coalesce(news_retry_of::text,'')
) WHERE state IN ('queued','running');
