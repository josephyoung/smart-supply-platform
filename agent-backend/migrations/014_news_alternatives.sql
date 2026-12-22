-- Local media selected by Pi after the cover and in-article image, in source selection order.
ALTER TABLE article ADD COLUMN image_alternatives text[] NOT NULL DEFAULT '{}';
