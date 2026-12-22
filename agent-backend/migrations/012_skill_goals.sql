-- Only exact legacy setup templates. Keep operator edits, timers and prior observations.
-- The template migration keeps the prior price_version to preserve active prices.
-- Preserve existing news cursors across a strategy-only change, just as for a
-- timer edit. A later change to the actual task scope advances the scan version.
ALTER TABLE news_source ADD COLUMN scan_version integer NOT NULL DEFAULT 1;
ALTER TABLE agent_prompt ADD COLUMN scan_version integer NOT NULL DEFAULT 1;
UPDATE news_source SET scan_version=version WHERE version<>1;
UPDATE agent_prompt SET scan_version=version WHERE version<>1;

WITH defaults(kind,previous,goal) AS (VALUES
    ('fx', '查询北京时间当日官方人民币汇率中间价，优先中国外汇交易中心公布的数据，可直接查阅 https://www.chinamoney.com.cn/r/cms/www/chinamoney/data/fx/ccpr.json 。核实日期、货币方向和计价单位。提交美元与人民币及同一原文公布的其他币种，缺少当日数据时说明原因。', '查询任务指定日期的官方人民币汇率中间价及交叉汇率，保留发布机构原始数据。'),
    ('market', '按型号、规格和区域查找公开参考价。优先核实厂商官网、授权渠道或可信商家的原始商品页，选择有代表性的单卡或独立模组标价，保留原币、来源和计价条件。是否有货不影响参考价，售罄、预订、起订量和税费等单独说明。没有可核实的价格时说明原因。', '查询指定型号和销售区域的实物公开参考价，保留原币、销售条件和第一方原页。'),
    ('news', '跟踪 AI 算力、英伟达、海关通关与中美经贸动态，优先与加速卡、服务器、采购、进出口及供应链相关的最新进展。按来源指令和采集时间范围主动发现官方原文，逐篇核实，遗漏线索要补查。用中文写有独立信息的摘要和完整正文，保留关键事实、条件、影响范围和来源，不推测未披露内容。按启用的分类选择一个主分类，无法确定时待分类，提取标签。优先保存来源原图，缺图使用主题配图。', '采编指定范围内与算力、英伟达、通关及中美经贸相关的最新官方资讯，交付中文摘要、正文、原图和分类标签。')
)
UPDATE agent_prompt a SET instruction=d.goal,updated=now(),
    version=a.version+CASE WHEN EXISTS(SELECT 1 FROM run WHERE kind=a.kind) THEN 1 ELSE 0 END
FROM defaults d WHERE a.kind=d.kind AND a.instruction=d.previous;

WITH defaults(region,previous,goal) AS (VALUES
    ('APAC_EX_CN', '查亚太市场（不含中国大陆）的公开标价。可用当地语言和厂商料号检索，说明销售地、实际币种及税费。', '查亚太市场（不含中国大陆）的公开标价。'),
    ('CN_MAINLAND', '查中国大陆市场的公开标价。可用中文型号、英文全称或厂商料号检索，说明销售地、人民币单位及含税情况。', '查中国大陆市场的公开标价。'),
    ('EUROPE', '查欧洲市场（含英国）的公开标价。可用当地语言和厂商料号检索，注明销售国家、原币及 VAT 情况。', '查欧洲市场（含英国）的公开标价。'),
    ('NORTH_AMERICA', '查北美市场的公开标价。可用英文全称或厂商料号检索，说明销售国家、实际币种及税费。', '查北美市场的公开标价。')
)
UPDATE market_rule m SET instruction=d.goal, version=m.version+1
FROM defaults d WHERE m.region=d.region AND m.instruction=d.previous;

WITH defaults(name,previous,goal) AS (VALUES
    ('海关总署公告', '从中国海关总署、政府门户、中国电子口岸 https://www.chinaport.gov.cn/policy/document/index.html 和国际贸易单一窗口跟踪通关与关税政策。聚焦通用进出口申报、货运、报关企业及电子设备进出口。仅采用官方网页，区分页面发布时间、落款和施行时间。无关行业专属规定和个人旅行不在范围内。 核实后分批提交并上架。', '跟踪通用进出口申报、货运、报关企业及电子设备的官方通关与关税政策，排除无关行业专属规定和个人旅行。核实后上架。'),
    ('算力基础设施官方动态', '跟踪全球 AI 算力、AI 工厂、超算、数据中心建设、采购和部署进展。优先并行查看 EuroHPC https://www.eurohpc-ju.europa.eu/news_en 、美国能源部、国家实验室、AMD、云厂商或运营单位的官方发布。仅用直接当事方原文。说明项目节点、已披露容量和实际进展，区分计划与已投运。 在时间范围内按最新日期优先覆盖相关事件，核实后分批提交并上架。', '跟踪全球 AI 算力、AI 工厂、超算、数据中心建设、采购与部署进展。仅采用直接当事方原文，核实后上架。'),
    ('NVIDIA 官方新闻', '查阅 NVIDIA 新闻中心 https://nvidianews.nvidia.com/news 、官方博客 https://blogs.nvidia.com/recent-news/ 和技术博客的近期文章，跟踪英伟达 GPU、加速计算、服务器、互联、推理部署和软件平台的最新动态。仅采用 NVIDIA 原文，写明产品、可用性和性能指标的条件。 在时间范围内按最新日期优先覆盖相关事件，核实后分批提交并上架。', '跟踪 NVIDIA 官方发布的 GPU、加速计算、服务器、互联、推理部署及软件平台动态。核实后上架。'),
    ('中美经贸官方发布', '采集与中美双方直接有关的贸易磋商、关税与对华出口管制。优先看商务部 https://www.mofcom.gov.cn/xwfb/index.html 例行发布会的提问实录和发言人谈话、美国商务部及美国贸易代表办公室官方原文，追查磋商安排及延期等最新消息。不要扩展为其他国家、一般出口业务或国内活动。 核实后分批提交并上架。', '跟踪中美双方直接相关的贸易磋商、关税和对华出口管制的官方发布，排除其他国家和无关活动。核实后上架。'),
    ('行业公开动态', '搜索近期算力、英伟达、海关政策、中美贸易的官方最新消息，优先原始发布机构。', '跟踪算力、英伟达、海关政策和中美贸易的最新官方消息。')
)
UPDATE news_source s SET instruction=d.goal,
    version=s.version+CASE WHEN EXISTS(SELECT 1 FROM run WHERE kind='news' AND target=s.id) THEN 1 ELSE 0 END
FROM defaults d WHERE s.name=d.name AND s.kind='search' AND s.instruction=d.previous;
