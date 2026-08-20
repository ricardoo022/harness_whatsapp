"""Dynamic agent loader.

Imports agents from the catalog at runtime, allowing the API and the
Worker to load any agent registered by name.

Each agent must have an agent.py file with a build_graph() function
in the agents/catalog/{agent_id}/ directory.

Usage:
    from whatsapp_langchain.agents.loader import load_graph, list_agents

    graph = load_graph("waitlist_negotiator", checkpointer=saver)
    agents = list_agents()  # ["waitlist_negotiator"]
"""

import importlib
from pathlib import Path

import structlog
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.store.base import BaseStore

logger = structlog.get_logger()

# Agent catalog directory
CATALOG_DIR = Path(__file__).parent / "catalog"


class AgentNotFoundError(Exception):
    """Error raised when an agent_id doesn't exist in the catalog.

    Example:
        try:
            graph = load_graph("nonexistent_agent")
        except AgentNotFoundError as e:
            print(e.agent_id)  # "nonexistent_agent"
    """

    def __init__(self, agent_id: str):
        self.agent_id = agent_id
        super().__init__(f"Agente '{agent_id}' não encontrado no catálogo")


def load_graph(
    agent_id: str,
    checkpointer: BaseCheckpointSaver | None = None,
    store: BaseStore | None = None,
):
    """Loads and compiles an agent's graph by ID.

    Dynamically imports the catalog's agent.py module and calls build_graph().

    Args:
        agent_id: Agent identifier (directory name under catalog/).
        checkpointer: Checkpointer for state persistence.
                      None in dev, PostgresSaver in prod.
        store: Store for cross-thread semantic memory.
               None disables memory, AsyncPostgresStore in prod.

    Returns:
        CompiledStateGraph ready for invoke().

    Raises:
        AgentNotFoundError: If agent_id doesn't exist in the catalog.
    """
    agent_dir = CATALOG_DIR / agent_id
    if not agent_dir.is_dir():
        raise AgentNotFoundError(agent_id)

    module_path = f"whatsapp_langchain.agents.catalog.{agent_id}.agent"

    try:
        module = importlib.import_module(module_path)
    except ModuleNotFoundError as e:
        raise AgentNotFoundError(agent_id) from e

    if not hasattr(module, "build_graph"):
        raise AgentNotFoundError(agent_id)

    logger.info("agent_loaded", agent_id=agent_id)
    return module.build_graph(checkpointer=checkpointer, store=store)


def list_agents() -> list[str]:
    """Lists all agents available in the catalog.

    Scans directories under catalog/ that have an agent.py file
    with a build_graph() function.

    Returns:
        List of available agent_ids.
    """
    agents = []

    for path in sorted(CATALOG_DIR.iterdir()):
        if not path.is_dir():
            continue
        if path.name.startswith("_"):
            continue

        agent_file = path / "agent.py"
        if agent_file.exists():
            agents.append(path.name)

    return agents
