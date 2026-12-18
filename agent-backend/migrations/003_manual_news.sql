-- 原创资讯可以没有外部原文链接。保留已有链接的唯一约束和来源条目去重。
ALTER TABLE article ALTER COLUMN url DROP NOT NULL;
ALTER TABLE article ADD CONSTRAINT article_origin
    CHECK (url IS NOT NULL OR (source_id = 'manual' AND btrim(external_id) <> ''));
