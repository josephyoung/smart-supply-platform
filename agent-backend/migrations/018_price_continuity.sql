-- A day with only a floor edit must not withdraw the published price.
ALTER TABLE daily ADD COLUMN retail_withdrawn boolean NOT NULL DEFAULT false,
    ADD CONSTRAINT withdrawn_retail_is_empty CHECK (NOT retail_withdrawn OR retail IS NULL);

-- Legacy withdrawals either inserted an empty daily row or cleared an existing
-- retail value. The audit trail distinguishes the latter from a floor-only edit.
UPDATE daily d SET retail_withdrawn=true
WHERE d.retail IS NULL AND (d.floor IS NULL OR EXISTS (
    SELECT 1 FROM audit a WHERE a.resource='daily'
    AND a.new_value->>'sku'=d.sku AND a.new_value->>'day'=d.day::text
    AND a.new_value->>'retail' IS NULL
    AND (a.old_value->>'retail' IS NOT NULL OR a.new_value->>'floor' IS NULL)
));

-- Only the timer's own USD/CNY runs may spend its retry allowance.
ALTER TABLE run ADD COLUMN fx_scheduled boolean NOT NULL DEFAULT false;

-- Restore a plan displaced by an early lookup on the upgrade day. Do not
-- replay any plan already attempted at/after its scheduled time.
WITH clock AS (
    SELECT (now() AT TIME ZONE 'Asia/Shanghai')::date AS day
), plan AS (
    SELECT day, (day + at_local) AT TIME ZONE 'Asia/Shanghai' AS scheduled
    FROM fx_schedule CROSS JOIN clock WHERE enabled
)
UPDATE fx_schedule s SET due=p.scheduled, misses=0
FROM plan p
WHERE s.enabled AND s.due<>p.scheduled AND s.last_day IS DISTINCT FROM p.day
  AND NOT EXISTS (SELECT 1 FROM fx WHERE day=p.day)
  AND EXISTS (SELECT 1 FROM run WHERE kind='fx' AND target=p.day::text AND NOT preview
              AND created<p.scheduled AND result->>'status'='missing')
  AND NOT EXISTS (SELECT 1 FROM run WHERE kind='fx' AND target=p.day::text AND NOT preview
                  AND (created>=p.scheduled OR state IN ('queued','running')));
