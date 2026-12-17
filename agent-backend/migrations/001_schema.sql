CREATE TABLE product (
    seq bigint GENERATED ALWAYS AS IDENTITY,
    sku text PRIMARY KEY, name text NOT NULL, series text NOT NULL,
    intro text NOT NULL DEFAULT '', unit text NOT NULL DEFAULT '台', specs jsonb NOT NULL DEFAULT '{}',
    image text, active boolean NOT NULL DEFAULT true,
    domestic int CHECK(domestic>=0), overseas int CHECK(overseas>=0),
    domestic_location text, overseas_location text,
    version bigint NOT NULL DEFAULT 1, updated timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX product_name ON product(lower(name));
CREATE TABLE daily (
    sku text REFERENCES product, day date, floor numeric(18,2), retail numeric(18,2),
    PRIMARY KEY(sku,day)
);
CREATE TABLE import_batch (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(), day date NOT NULL,
    changes jsonb NOT NULL, applied boolean NOT NULL DEFAULT false
);
CREATE TABLE fx (
    day date, version int, rate numeric(16,4) NOT NULL CHECK(rate>0),
    adopted timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(day,version)
);
CREATE TABLE market_rule (
    region text PRIMARY KEY, instruction text NOT NULL DEFAULT '', version int NOT NULL DEFAULT 1,
    interval_minutes int NOT NULL DEFAULT 360, valid_hours int NOT NULL DEFAULT 48,
    enabled boolean NOT NULL DEFAULT true, due timestamptz NOT NULL DEFAULT now()
);
INSERT INTO market_rule(region) VALUES ('CN_MAINLAND'),('NORTH_AMERICA'),('EUROPE'),('APAC_EX_CN');
CREATE TABLE manual_price (
    sku text REFERENCES product, region text REFERENCES market_rule,
    mode text NOT NULL, amount numeric(18,2), version int NOT NULL DEFAULT 1,
    updated timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(sku,region)
);
CREATE TABLE observation (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    sku text REFERENCES product, region text REFERENCES market_rule,
    rule_version int NOT NULL, state text NOT NULL, evidence jsonb NOT NULL,
    collected_at timestamptz NOT NULL DEFAULT clock_timestamp(), expires timestamptz NOT NULL
);
CREATE INDEX observation_latest ON observation(sku,region,rule_version,id DESC);
CREATE TABLE cross_rate (
    currency text, day date, usd_per_unit numeric(22,10) NOT NULL CHECK(usd_per_unit>0),
    source text NOT NULL, PRIMARY KEY(currency,day)
);
CREATE TABLE category (
    id text PRIMARY KEY, name text NOT NULL, description text NOT NULL DEFAULT '',
    sort int NOT NULL, enabled boolean NOT NULL DEFAULT true,
    seq bigint GENERATED ALWAYS AS IDENTITY, version int NOT NULL DEFAULT 1
);
CREATE UNIQUE INDEX category_name ON category(lower(name));
INSERT INTO category(id,name,description,sort) VALUES
 ('compute','算力趋势','算力基础设施、芯片技术与行业趋势',10),
 ('nvidia','英伟达动态','英伟达产品发布、技术进展与公司动态',20),
 ('customs','海关政策','海关监管、进出口统计与通关政策',30),
 ('trade','中美贸易','中美贸易政策、出口管制与关税调整',40);
CREATE TABLE news_source (
    id text PRIMARY KEY, name text NOT NULL, kind text NOT NULL, url text,
    instruction text NOT NULL, enabled boolean NOT NULL, interval_minutes int NOT NULL,
    due timestamptz NOT NULL DEFAULT now(), version int NOT NULL DEFAULT 1
);
INSERT INTO news_source(id,name,kind,instruction,enabled,interval_minutes) VALUES
 ('industry','行业公开动态','search','搜索近期算力、英伟达、海关政策、中美贸易的官方最新消息，优先原始发布机构。',true,120);
CREATE TABLE article (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_id text NOT NULL, external_id text NOT NULL, source_name text NOT NULL,
    url text NOT NULL UNIQUE, published_at timestamptz,
    title text NOT NULL, markdown text NOT NULL,
    category_id text REFERENCES category, tags text[] NOT NULL, cover text, alt text,
    visible boolean NOT NULL DEFAULT false, version int NOT NULL DEFAULT 1,
    updated timestamptz NOT NULL DEFAULT now(), UNIQUE(source_id,external_id)
);
CREATE TABLE source_revision (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    article_id bigint REFERENCES article, fetched timestamptz NOT NULL DEFAULT now(),
    digest text NOT NULL, payload jsonb NOT NULL, UNIQUE(article_id,digest)
);
CREATE TABLE company (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, section text NOT NULL,
    title text NOT NULL DEFAULT '', markdown text NOT NULL, icon text, sort int NOT NULL DEFAULT 0,
    date date, type text, place text, version int NOT NULL DEFAULT 1
);
CREATE UNIQUE INDEX single_copy ON company(section) WHERE section IN ('intro','overview');
INSERT INTO company(section,markdown) VALUES ('intro',''),('overview','');
CREATE TABLE media (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(), name text NOT NULL, mime text NOT NULL,
    data bytea NOT NULL, origin text NOT NULL, created timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE media_link (
    media_id uuid REFERENCES media, owner text, owner_id text, title text NOT NULL,
    PRIMARY KEY(media_id,owner,owner_id)
);
CREATE TABLE run (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(), kind text NOT NULL, target text NOT NULL,
    version int NOT NULL, sku text, preview boolean NOT NULL DEFAULT false, state text NOT NULL DEFAULT 'queued',
    created timestamptz NOT NULL DEFAULT clock_timestamp(), started timestamptz, finished timestamptz,
    attempts int NOT NULL DEFAULT 0, lease uuid, deadline timestamptz, result jsonb NOT NULL DEFAULT '{}'
);
CREATE INDEX job_queue ON run(state,created);
CREATE UNIQUE INDEX active_job ON run(kind,target,coalesce(sku,''),version,preview) WHERE state IN ('queued','running');
CREATE TABLE audit (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, at timestamptz DEFAULT clock_timestamp(),
    resource text NOT NULL, operation text NOT NULL, old_value jsonb, new_value jsonb
);
CREATE FUNCTION track_changes() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO audit(resource,operation,old_value,new_value)
    VALUES(TG_TABLE_NAME,TG_OP,to_jsonb(OLD),to_jsonb(NEW));
    RETURN NULL;
END $$;
DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['product','daily','market_rule','manual_price','article','company','category','news_source','cross_rate']
    LOOP
        EXECUTE format('CREATE TRIGGER track AFTER INSERT OR UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION track_changes()', t);
    END LOOP;
END $$;
