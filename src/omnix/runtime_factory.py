"""Load the agent runtime only when an authorised task actually needs it."""


def create_agent_runtime(*args, **kwargs):
    from .runtime import AgentRuntime

    return AgentRuntime(*args, **kwargs)
