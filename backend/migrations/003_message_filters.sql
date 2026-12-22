-- v2.0.0 backend delivery | MySQL 8.4+
-- Adds the per-turn retrieval scope that explains how a follow-up was authorized.
-- Apply once to a v2 database (fresh schema.sql already contains this column).
SET NAMES utf8mb4;
SET time_zone = '+00:00';

ALTER TABLE messages
  ADD COLUMN filters JSON NULL AFTER warnings,
  ADD CONSTRAINT ck_message_filters
    CHECK (filters IS NULL OR JSON_TYPE(filters) = 'OBJECT');
