ALTER TABLE article ADD COLUMN published_on date, ADD COLUMN publication_note text,
    ADD COLUMN collected_at timestamptz,
    ADD CONSTRAINT article_publication_precision CHECK(published_at IS NULL OR published_on IS NULL);
UPDATE article a SET collected_at=(SELECT min(fetched) FROM source_revision WHERE article_id=a.id);
ALTER TABLE article ALTER COLUMN collected_at SET DEFAULT clock_timestamp();
ALTER TABLE news_source ADD COLUMN backfill_days int NOT NULL DEFAULT 30 CHECK(backfill_days>0);
ALTER TABLE run ADD COLUMN news_backfill_days int
    CHECK(news_backfill_days IS NULL OR (news_backfill_days>0 AND kind='news'));
CREATE INDEX news_run_history ON run(target,version,prompt_version,started DESC)
    WHERE kind='news' AND NOT preview;

-- Upgrade only the unchanged factory prompt. Never reset an owner's edits.
UPDATE agent_prompt SET instruction='跟踪 AI 算力、英伟达、海关通关与中美经贸动态，优先与加速卡、服务器、采购、进出口及供应链相关的最新进展。按来源指令和采集时间范围主动发现官方原文，逐篇核实，遗漏线索要补查。用中文写有独立信息的摘要和完整正文，保留关键事实、条件、影响范围和来源，不推测未披露内容。按启用的分类选择一个主分类，无法确定时待分类，提取标签。优先保存来源原图，缺图使用主题配图。',
    updated=now(), version=version+CASE WHEN EXISTS(SELECT 1 FROM run WHERE kind='news') THEN 1 ELSE 0 END
WHERE kind='news' AND version=1 AND instruction='采编近期行业消息，优先核实直接发布机构的原文。若来源要求官方消息，只采用原始发布主体的公告。依据启用分类的描述选择主分类，无法确定时待分类。提取关键词，选取相关原图和主题配图，使用中文撰写摘要与正文。每次优先提交最多三条有明确事实依据、适合展示的资讯。';
