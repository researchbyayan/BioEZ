-- BioEZ's own area in the Neon project it shares with ChemEZ's sign-in. Nothing here touches ChemEZ's tables.
-- Safe to run more than once.
CREATE SCHEMA IF NOT EXISTS bioez_backup;

-- One row per signed-in computer. Only a hash of its token is kept.
CREATE TABLE IF NOT EXISTS bioez_backup.devices (
  token_hash TEXT PRIMARY KEY,
  owner TEXT NOT NULL,
  created TIMESTAMPTZ NOT NULL DEFAULT now(),
  expires TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS devices_owner ON bioez_backup.devices (owner);

CREATE TABLE IF NOT EXISTS bioez_backup.profiles (
  owner TEXT PRIMARY KEY,
  profile JSONB NOT NULL,
  updated TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- The chats themselves are files in the private "bioez" bucket; this is their list.
CREATE TABLE IF NOT EXISTS bioez_backup.chat_index (
  namespace TEXT NOT NULL,
  id TEXT NOT NULL,
  title TEXT NOT NULL,
  updated TEXT NOT NULL,
  pinned BOOLEAN NOT NULL,
  archived BOOLEAN NOT NULL,
  digest TEXT NOT NULL,
  PRIMARY KEY (namespace, id)
);

-- Flashcards, quizzes, results, Guide Me sessions and the chosen AI service. A deleted item keeps its row, without data.
CREATE SEQUENCE IF NOT EXISTS bioez_backup.item_revision;
CREATE TABLE IF NOT EXISTS bioez_backup.items (
  owner TEXT NOT NULL,
  kind TEXT NOT NULL,
  id TEXT NOT NULL,
  data JSONB,
  revision BIGINT NOT NULL DEFAULT nextval('bioez_backup.item_revision'),
  PRIMARY KEY (owner, kind, id)
);
CREATE INDEX IF NOT EXISTS items_revision ON bioez_backup.items (owner, revision);

-- AI service keys, encrypted by the service before they are stored (AES-256-GCM).
CREATE TABLE IF NOT EXISTS bioez_backup.api_keys (
  owner TEXT NOT NULL,
  name TEXT NOT NULL,
  iv BYTEA NOT NULL,
  ciphertext BYTEA NOT NULL,
  updated TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (owner, name)
);
