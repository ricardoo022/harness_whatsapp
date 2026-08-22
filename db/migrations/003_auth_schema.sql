-- Creates the "auth" schema for logical separation of Better Auth tables.
-- Better Auth uses this schema via search_path in the frontend's connection string.
-- The application's own tables (message_queue, conversations, etc.) stay in "public".
CREATE SCHEMA IF NOT EXISTS auth;
