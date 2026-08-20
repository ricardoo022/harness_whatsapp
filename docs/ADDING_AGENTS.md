# Creating Agents

This guide defines the standard contract for new agents in this template.

## Agent Contract

Each agent must live under:

```text
src/whatsapp_langchain/agents/catalog/<agent_id>/
├── __init__.py
├── agent.py
├── graph.py
└── prompts.py
```

### Rules

- `agent.py` must expose `build_graph(checkpointer=None, store=None)`
- `graph.py` must export a `graph` variable for `langgraph dev`
- `prompts.py` must contain `SYSTEM_PROMPT`
- don't import modules from `server/` or `worker/` inside the agent

## Step by step

### 1. Create the structure

```bash
mkdir -p src/whatsapp_langchain/agents/catalog/meu_agente
touch src/whatsapp_langchain/agents/catalog/meu_agente/__init__.py
```

### 2. Create the prompt

```python
# prompts.py
SYSTEM_PROMPT = """Você é um assistente especializado em onboarding.
Responda em português brasileiro, de forma objetiva e útil."""
```

### 3. Implement `build_graph`

Use the central LLM factory (`shared.llm.create_chat_model`) and the centralized context middleware.

```python
# agent.py
from langchain.agents import create_agent
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.store.base import BaseStore

from whatsapp_langchain.agents.middleware import get_context_middleware
from whatsapp_langchain.agents.tools import read_memory, save_memory
from whatsapp_langchain.shared.llm import create_chat_model

from .prompts import SYSTEM_PROMPT


def build_graph(
    checkpointer: BaseCheckpointSaver | None = None,
    store: BaseStore | None = None,
):
    model = create_chat_model()
    middleware = get_context_middleware()
    tools = [save_memory, read_memory] if store else []

    return create_agent(
        model=model,
        tools=tools,
        system_prompt=SYSTEM_PROMPT,
        middleware=middleware,
        checkpointer=checkpointer,
        store=store,
    )
```

### 4. Export the graph for Studio

```python
# graph.py
from langgraph.store.memory import InMemoryStore

from whatsapp_langchain.agents.catalog.meu_agente.agent import build_graph

store = InMemoryStore()
graph = build_graph(store=store)
```

### 5. Register in `langgraph.json`

```json
{
  "dependencies": ["."],
  "graphs": {
    "waitlist_negotiator": "./src/whatsapp_langchain/agents/catalog/waitlist_negotiator/graph.py:graph",
    "meu_agente": "./src/whatsapp_langchain/agents/catalog/meu_agente/graph.py:graph"
  },
  "env": ".env"
}
```

## Context and memory

### Conversation context

`get_context_middleware()` applies the strategy configured via `.env`:
- `trim`
- `summarize`
- `none`

### Cross-thread memory

When `store` is provided:
- the `save_memory` tool persists relevant facts about the user
- the `read_memory` tool retrieves relevant memories via semantic search

To work correctly, the runtime needs to receive:
- `thread_id` (conversation)
- `user_id` (user identity; in this project it comes from the phone number in the Twilio payload)

Example `config` on invoke:

```python
config={
  "configurable": {
    "thread_id": "+5511999999999:meu_agente",
    "user_id": "+5511999999999"
  }
}
```

## Best practices

- keep prompts and domain rules in `prompts.py`
- use tools only for external effects/durable state
- avoid infrastructure logic inside the agent
- prefer middleware for cross-cutting context policies
- for semantic memory, use explicit tools (`save_memory`/`read_memory`)
- test in Studio first, then in the asynchronous API/Worker flow

## Review checklist

- `build_graph` accepts `checkpointer` and `store`
- the agent loads with `load_graph("meu_agente")`
- context works with the chosen `CONTEXT_STRATEGY`
- memory save/recall via tools works with `MEMORY_ENABLED=true`
- minimal tests cover the agent's creation and basic execution
