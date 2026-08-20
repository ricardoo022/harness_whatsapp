# Database

This document explains the project's tables and provides inspection
queries for operational validation (queue, conversation, and semantic
memory via tools).

## Overview

PostgreSQL holds three blocks of data:

1. Application tables (`message_queue`, `conversations`, `_migrations`)
2. LangGraph checkpointer tables (`checkpoints`, `checkpoint_writes`, `checkpoint_blobs`, `checkpoint_migrations`)
3. Semantic memory tables (`store`, `store_vectors`, `store_migrations`, `vector_migrations`)

## Application Tables

### `_migrations`

Tracks local SQL migrations (`db/migrations/*.sql`).

### `message_queue`

Operational message queue.

Main fields:
- `message_id`: external id (e.g. Twilio MessageSid)
- `phone_number`, `agent_id`, `thread_id`
- `incoming_message`: original input
- `media_url`, `media_type`
- `normalized_input`: final text sent to the agent (when present)
- `media_processing_status`: `none | processed | disabled | failed | unsupported`
- `media_processing_error`: media preprocessing error
- `status`: `queued | processing | done | failed`
- `response`, `error`, `attempts`, `max_attempts`, `process_after`

### `conversations`

Per-conversation summary (`phone_number + agent_id`) for the admin panel.

## LangGraph Tables

### `checkpoints`

State snapshots per `thread_id`.

### `checkpoint_writes`

Incremental events per channel (includes the `messages` channel).
The payload lives in `blob` (msgpack).

### `checkpoint_blobs`

Auxiliary checkpointer blobs.

### `checkpoint_migrations`

Internal checkpointer schema tracking.

## Semantic Memory Tables

### `store`

Memories in JSON, per namespace/prefix.
For this project, the default is:
- `prefix = "<user_id>.memories"`
- no tenant namespaces (`tenant_user`/`tenant_shared`)

### `store_vectors`

Vector embeddings for `store` (HNSW + `vector`).

### `store_migrations` and `vector_migrations`

Internal vector store schema tracking.

## Ready-to-Use Queries

### 1) Which media formats have come in

```sql
SELECT media_type, COUNT(*) AS total
FROM message_queue
WHERE media_type IS NOT NULL
GROUP BY media_type
ORDER BY total DESC;
```

### 2) Full history of a conversation (queue + response)

```sql
SELECT
  id,
  message_id,
  phone_number,
  media_type,
  media_processing_status,
  status,
  incoming_message,
  normalized_input,
  response,
  media_processing_error,
  error,
  created_at,
  processed_at
FROM message_queue
WHERE phone_number = '+5511999999999'
ORDER BY id DESC;
```

### 3) A user's saved memories

```sql
SELECT
  prefix,
  key,
  value->>'memory' AS memory,
  created_at
FROM store
WHERE prefix = '+5511999999999.memories'
ORDER BY created_at DESC;
```

### 4) Evidence of a save to the store (durable per-user memory)

```sql
SELECT
  prefix,
  key,
  value->>'memory' AS memory,
  updated_at
FROM store
WHERE prefix = '+5511999999999.memories'
ORDER BY updated_at DESC
LIMIT 20;
```

### 5) Evidence of recall in the output (final response to the user)

```sql
SELECT
  id,
  message_id,
  phone_number,
  status,
  left(response, 220) AS response_preview,
  created_at
FROM message_queue
WHERE phone_number = '+5511999999999'
  AND status = 'done'
ORDER BY id DESC
LIMIT 20;
```

### 6) Technical inspection of messages persisted in the checkpoint

```sql
SELECT
  checkpoint_id,
  channel,
  type,
  octet_length(blob) AS bytes,
  left(encode(blob, 'escape'), 600) AS blob_preview
FROM checkpoint_writes
WHERE thread_id = '+5511999999999:waitlist_negotiator'
  AND channel = 'messages'
ORDER BY checkpoint_id DESC
LIMIT 20;
```

### 7) Most recent conversations (admin panel view)

```sql
SELECT
  phone_number,
  agent_id,
  thread_id,
  last_message,
  last_message_at,
  message_count
FROM conversations
ORDER BY last_message_at DESC
LIMIT 50;
```

## Notes

- `conversations` shows only a summary; it doesn't show save/recall details.
- A memory save is observed in `store` (`prefix = "<user_id>.memories"`).
- Recall is observed in the final output (`message_queue.response`) and in the worker's logs (`memory_read`).
- `message_queue.status='done'` means the cycle ended with a response to the user,
  including automatic responses when media is disabled or fails.
