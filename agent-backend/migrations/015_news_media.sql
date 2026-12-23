-- A local image may have a different publisher URL on each article using it.
ALTER TABLE media_link ADD COLUMN source_url text;
CREATE INDEX news_media_content ON media(origin, sha256(data))
    WHERE origin IN ('source','news-card');

-- Recover unambiguous, single-photo receipts only. Keep older edits and
-- multi-photo records unassigned rather than guessing their original URL.
WITH receipts AS (
    SELECT a.id, a.cover, min(item->'saved_image_urls'->>0) AS url
    FROM run r
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE WHEN jsonb_typeof(r.result->'items')='array' THEN r.result->'items' ELSE '[]' END
    ) item
    JOIN article a ON a.url=item->>'url'
    WHERE r.kind='news' AND r.state='done' AND NOT r.preview AND r.target=a.source_id
      AND a.version=1 AND item->>'image_origin'='source'
      AND jsonb_typeof(item->'saved_image_urls')='array'
      AND item->'saved_image_urls'->>0 LIKE 'https://%'
      AND item->'saved_image_urls'->1 IS NULL
      AND EXISTS (SELECT 1 FROM source_revision sr WHERE sr.article_id=a.id
                  AND sr.payload->>'cover'=a.cover AND sr.payload->>'markdown'=a.markdown)
    GROUP BY a.id, a.cover
    HAVING count(DISTINCT item->'saved_image_urls'->>0)=1
)
UPDATE media_link l SET source_url=r.url
FROM receipts r JOIN media m ON r.cover='/media/'||m.id::text AND m.origin='source'
WHERE l.owner='news' AND l.owner_id=r.id::text AND l.media_id=m.id;
