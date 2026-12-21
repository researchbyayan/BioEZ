-- BioEZ shared database schema for Neon (run in the Neon SQL editor).
-- Safe to run more than once.

CREATE SCHEMA IF NOT EXISTS shared;

CREATE TABLE IF NOT EXISTS shared.profiles (
  user_id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  email TEXT,
  country TEXT NOT NULL,
  birth_year INTEGER NOT NULL CHECK (birth_year >= 1900),
  school TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  consent_version TEXT NOT NULL,
  consent_at TIMESTAMPTZ NOT NULL,
  updates_opt_in BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE IF NOT EXISTS shared.app_profiles (
  user_id TEXT NOT NULL,
  app_slug TEXT NOT NULL,
  level TEXT NOT NULL,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  PRIMARY KEY (user_id, app_slug)
);

CREATE TABLE IF NOT EXISTS shared.api_keys (
  user_id TEXT NOT NULL,
  slot TEXT NOT NULL CHECK (slot IN ('chat', 'vision')),
  provider TEXT NOT NULL,
  iv BYTEA NOT NULL,
  ciphertext BYTEA NOT NULL,
  last4 TEXT NOT NULL,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  PRIMARY KEY (user_id, slot, provider)
);

CREATE TABLE IF NOT EXISTS shared.usage (
  user_id TEXT NOT NULL,
  day DATE NOT NULL,
  count INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (user_id, day)
);
