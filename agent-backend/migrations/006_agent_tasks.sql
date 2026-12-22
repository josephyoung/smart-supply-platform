-- Editable task defaults. Existing region and source instructions remain independent.
CREATE TABLE agent_prompt (
    kind text PRIMARY KEY, instruction text NOT NULL, version int NOT NULL DEFAULT 1,
    updated timestamptz NOT NULL DEFAULT now()
);
INSERT INTO agent_prompt(kind,instruction) VALUES
('market','按型号、规格和地区查当地目前在售的单卡或独立模块采购价，优先核实原始商家、厂商或交易页面。区分 PCIe、SXM 等变体、成色、库存、税费、数量和销售地。整机、租赁、套装、批发阶梯价、历史促销、缺货和仅询价等仅作补充线索，不拆算成单价。可保留当地原币。说明选择依据，未查到可靠单价时说明原因。'),
('news','采编近期行业消息，优先核实直接发布机构的原文。若来源要求官方消息，只采用原始发布主体的公告。依据启用分类的描述选择主分类，无法确定时待分类。提取关键词，选取相关原图和主题配图，使用中文撰写摘要与正文。每次优先提交最多三条有明确事实依据、适合展示的资讯。'),
('fx','查询北京时间当日官方人民币汇率中间价，优先中国外汇交易中心公布的数据，可直接查阅 https://www.chinamoney.com.cn/r/cms/www/chinamoney/data/fx/ccpr.json 。核实日期、货币方向和计价单位。提交美元与人民币及同一原文公布的其他币种，缺少当日数据时说明原因。');
CREATE TRIGGER track AFTER UPDATE ON agent_prompt FOR EACH ROW EXECUTE FUNCTION track_changes();

ALTER TABLE run ADD COLUMN prompt_version int NOT NULL DEFAULT 1,
    ADD COLUMN prompt_override text;
-- A draft preview must never reuse an unrelated active preview.
DROP INDEX active_job;
CREATE UNIQUE INDEX active_job ON run(kind,target,coalesce(sku,''),version,preview,prompt_version,
    md5(coalesce(prompt_override,''))) WHERE state IN ('queued','running');

-- Also works with local installations containing the previous FX schema.
ALTER TABLE fx ADD COLUMN IF NOT EXISTS origin text NOT NULL DEFAULT 'manual',
    ADD COLUMN IF NOT EXISTS source_url text,
    ADD COLUMN IF NOT EXISTS source_day date,
    ADD COLUMN IF NOT EXISTS published_at timestamptz,
    ADD COLUMN IF NOT EXISTS run_id uuid REFERENCES run(id);
ALTER TABLE cross_rate ADD COLUMN IF NOT EXISTS origin text NOT NULL DEFAULT 'manual',
    ADD COLUMN IF NOT EXISTS run_id uuid REFERENCES run(id);
CREATE TABLE IF NOT EXISTS fx_schedule (
    id boolean PRIMARY KEY DEFAULT true CHECK(id), enabled boolean NOT NULL DEFAULT true,
    at_local time NOT NULL DEFAULT '09:20', retry_minutes int NOT NULL DEFAULT 15,
    version int NOT NULL DEFAULT 1, due timestamptz, misses int NOT NULL DEFAULT 0,
    last_day date, CHECK(enabled=(due IS NOT NULL))
);
ALTER TABLE fx_schedule ADD COLUMN IF NOT EXISTS max_retries int NOT NULL DEFAULT 2;
INSERT INTO fx_schedule(due) VALUES (
    ((now() AT TIME ZONE 'Asia/Shanghai')::date + time '09:20') AT TIME ZONE 'Asia/Shanghai'
) ON CONFLICT DO NOTHING;
