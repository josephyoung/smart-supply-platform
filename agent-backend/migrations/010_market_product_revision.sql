-- A SKU is stable even when the owner replaces its hardware specification.
-- The day price/stock version changes much more frequently than the model.
ALTER TABLE product ADD COLUMN model_revision bigint NOT NULL DEFAULT 1,
    ADD COLUMN brand text NOT NULL DEFAULT '';
ALTER TABLE observation ADD COLUMN model_revision bigint NOT NULL DEFAULT 1;
ALTER TABLE run ADD COLUMN model_revision bigint NOT NULL DEFAULT 1;
ALTER TABLE manual_price ADD COLUMN model_revision bigint NOT NULL DEFAULT 1;
ALTER TABLE manual_price DROP CONSTRAINT manual_price_pkey,
    ADD PRIMARY KEY (sku,region,model_revision);

CREATE FUNCTION revise_market_product() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF (NEW.name,NEW.series,NEW.unit,NEW.specs,NEW.brand) IS DISTINCT FROM
       (OLD.name,OLD.series,OLD.unit,OLD.specs,OLD.brand) THEN
        NEW.model_revision := OLD.model_revision + 1;
    END IF;
    IF NEW.model_revision <> OLD.model_revision OR (OLD.active AND NOT NEW.active) THEN
        UPDATE run SET state='cancelled', finished=clock_timestamp(), lease=NULL, deadline=NULL,
            result='{"reason":"configuration_changed"}'
        WHERE kind='market' AND sku=OLD.sku AND state IN ('queued','running');
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER market_product BEFORE UPDATE OF name,series,unit,specs,brand,active ON product
    FOR EACH ROW EXECUTE FUNCTION revise_market_product();
