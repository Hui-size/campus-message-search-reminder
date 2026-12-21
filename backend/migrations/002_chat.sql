-- v1.0.0 -> v2.0.0. Stop writes; verify backup and original index name kb_id before applying.
SET NAMES utf8mb4;
SET time_zone = '+00:00';

CREATE TABLE message_sources (
  source_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL PRIMARY KEY,
  user_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  kb_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  name VARCHAR(80) NOT NULL,
  kind ENUM('group','direct') NOT NULL,
  timezone VARCHAR(64) NOT NULL DEFAULT 'Asia/Shanghai' CHECK (timezone='Asia/Shanghai'),
  created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  UNIQUE KEY uq_source_scope (user_id,kb_id,source_id),
  FOREIGN KEY (user_id,kb_id) REFERENCES knowledge_bases(user_id,kb_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

ALTER TABLE documents
  ADD COLUMN source_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NULL,
  ADD COLUMN dedup_scope CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL DEFAULT 'file';

-- The non-null default backfills legacy attachments before replacing the unique key.
ALTER TABLE documents
  DROP INDEX kb_id,
  ADD UNIQUE KEY uq_document_content (kb_id,dedup_scope,sha256),
  ADD UNIQUE KEY uq_batch (user_id,kb_id,doc_id,source_id),
  ADD CONSTRAINT ck_dedup CHECK ((source_id IS NULL AND dedup_scope='file') OR (source_id IS NOT NULL AND dedup_scope=source_id)),
  ADD CONSTRAINT fk_document_source FOREIGN KEY (user_id,kb_id,source_id) REFERENCES message_sources(user_id,kb_id,source_id);
ALTER TABLE chunks ADD UNIQUE KEY uq_chunk_scope (user_id,kb_id,doc_id,chunk_id);
ALTER TABLE reports ADD COLUMN source_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NULL, ADD COLUMN start_at DATETIME(3) NULL, ADD COLUMN end_at DATETIME(3) NULL;

CREATE TABLE chat_messages (
  msg_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL PRIMARY KEY,
  user_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  kb_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  source_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  doc_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  seq INT UNSIGNED NOT NULL CHECK (seq > 0),
  sender VARCHAR(255) COLLATE utf8mb4_bin NOT NULL,
  sent_at DATETIME(3) NOT NULL,
  body MEDIUMTEXT NOT NULL,
  UNIQUE KEY uq_sequence (doc_id,seq),
  UNIQUE KEY uq_message_scope (user_id,kb_id,doc_id,msg_id),
  INDEX ix_timeline (source_id,sent_at,seq),
  INDEX ix_author (source_id,sender,sent_at),
  FOREIGN KEY (user_id,kb_id,doc_id,source_id) REFERENCES documents(user_id,kb_id,doc_id,source_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE chunk_messages (
  user_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  kb_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  doc_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  chunk_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  msg_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  position INT UNSIGNED NOT NULL,
  PRIMARY KEY (chunk_id,position),
  UNIQUE KEY uq_reverse (msg_id,chunk_id),
  FOREIGN KEY (user_id,kb_id,doc_id,chunk_id) REFERENCES chunks(user_id,kb_id,doc_id,chunk_id),
  FOREIGN KEY (user_id,kb_id,doc_id,msg_id) REFERENCES chat_messages(user_id,kb_id,doc_id,msg_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE reminders (
  reminder_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL PRIMARY KEY,
  user_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  kb_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  request_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  request_hash CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  title VARCHAR(200) NOT NULL,
  assignee VARCHAR(80) NOT NULL DEFAULT '',
  location VARCHAR(200) NOT NULL DEFAULT '',
  due_at DATETIME(3) NOT NULL,
  remind_at DATETIME(3) NOT NULL,
  status ENUM('pending','completed','cancelled') NOT NULL DEFAULT 'pending',
  read_at DATETIME(3) NULL,
  evidence_ids JSON NOT NULL CHECK (JSON_TYPE(evidence_ids)='ARRAY' AND JSON_LENGTH(evidence_ids) BETWEEN 1 AND 100),
  version INT UNSIGNED NOT NULL DEFAULT 1 CHECK (version > 0),
  created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  updated_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
  CHECK (remind_at <= due_at),
  UNIQUE KEY uq_confirm (user_id,request_id),
  INDEX ix_remind (user_id,kb_id,status,remind_at),
  INDEX ix_deadline (user_id,kb_id,status,due_at),
  FOREIGN KEY (user_id,kb_id) REFERENCES knowledge_bases(user_id,kb_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
