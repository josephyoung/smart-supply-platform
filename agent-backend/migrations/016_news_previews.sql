-- A display copy shares the original's lifetime. Articles always keep the original.
ALTER TABLE media ADD COLUMN preview_of uuid REFERENCES media(id) ON DELETE CASCADE;
CREATE UNIQUE INDEX media_one_preview ON media(preview_of) WHERE preview_of IS NOT NULL;
