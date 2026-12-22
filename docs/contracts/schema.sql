-- v2.0.0 | MySQL 8.4+ | apply once to an empty schema selected by the caller
SET NAMES utf8mb4;
SET time_zone = '+00:00';

CREATE TABLE users (
  user_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL PRIMARY KEY,
  username VARCHAR(50) NOT NULL UNIQUE,
  password_hash VARCHAR(255) NOT NULL,
  created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE knowledge_bases (
  kb_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL PRIMARY KEY,
  user_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  name VARCHAR(100) NOT NULL,
  description VARCHAR(500) NOT NULL DEFAULT '',
  status ENUM('active','deleting','delete_failed') NOT NULL DEFAULT 'active',
  created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  updated_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
  UNIQUE (user_id,kb_id),
  UNIQUE (user_id,name),
  FOREIGN KEY (user_id) REFERENCES users(user_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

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

CREATE TABLE documents (
  doc_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL PRIMARY KEY,
  user_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  kb_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  filename VARCHAR(255) NOT NULL,
  storage_key VARCHAR(255) NOT NULL UNIQUE,
  sha256 CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  size_bytes BIGINT UNSIGNED NOT NULL CHECK (size_bytes > 0),
  status ENUM('pending','parsing','indexing','ready','failed','deleting','delete_failed') NOT NULL DEFAULT 'pending',
  error_code VARCHAR(64),
  error_message VARCHAR(500),
  created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  updated_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
  UNIQUE (user_id,kb_id,doc_id),
  source_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NULL,
  dedup_scope CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL DEFAULT 'file',
  UNIQUE KEY uq_document_content (kb_id,dedup_scope,sha256),
  UNIQUE KEY uq_batch (user_id,kb_id,doc_id,source_id),
  CONSTRAINT ck_dedup CHECK ((source_id IS NULL AND dedup_scope='file') OR (source_id IS NOT NULL AND dedup_scope=source_id)),
  CONSTRAINT fk_document_source FOREIGN KEY (user_id,kb_id,source_id) REFERENCES message_sources(user_id,kb_id,source_id),
  INDEX ix_doc_state (user_id,kb_id,status),
  FOREIGN KEY (user_id,kb_id) REFERENCES knowledge_bases(user_id,kb_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE chunks (
  chunk_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL PRIMARY KEY,
  user_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  kb_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  doc_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  chunk_index INT UNSIGNED NOT NULL,
  text TEXT NOT NULL,
  page INT UNSIGNED NULL CHECK (page IS NULL OR page > 0),
  created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  UNIQUE (doc_id,chunk_index),
  UNIQUE KEY uq_chunk_scope (user_id,kb_id,doc_id,chunk_id),
  FOREIGN KEY (user_id,kb_id,doc_id) REFERENCES documents(user_id,kb_id,doc_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE conversations (
  conversation_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL PRIMARY KEY,
  user_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  kb_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  title VARCHAR(100) NOT NULL,
  created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  updated_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
  UNIQUE (user_id,kb_id,conversation_id),
  FOREIGN KEY (user_id,kb_id) REFERENCES knowledge_bases(user_id,kb_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE messages (
  message_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL PRIMARY KEY,
  user_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  kb_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  conversation_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  seq INT UNSIGNED NOT NULL CHECK (seq > 0),
  role ENUM('user','assistant') NOT NULL,
  mode ENUM('local','hybrid') NOT NULL,
  content MEDIUMTEXT NOT NULL,
  sources JSON NOT NULL CHECK (JSON_TYPE(sources)='ARRAY'),
  warnings JSON NOT NULL CHECK (JSON_TYPE(warnings)='ARRAY'),
  filters JSON NULL CHECK (filters IS NULL OR JSON_TYPE(filters)='OBJECT'),
  created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  UNIQUE (conversation_id,seq),
  FOREIGN KEY (user_id,kb_id,conversation_id) REFERENCES conversations(user_id,kb_id,conversation_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE reports (
  report_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL PRIMARY KEY,
  user_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  kb_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  source_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NULL,
  start_at DATETIME(3) NULL,
  end_at DATETIME(3) NULL,
  topic VARCHAR(200) NOT NULL,
  mode ENUM('local','hybrid') NOT NULL,
  markdown MEDIUMTEXT NOT NULL,
  sources JSON NOT NULL CHECK (JSON_TYPE(sources)='ARRAY'),
  warnings JSON NOT NULL CHECK (JSON_TYPE(warnings)='ARRAY'),
  created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  FOREIGN KEY (user_id,kb_id) REFERENCES knowledge_bases(user_id,kb_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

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
