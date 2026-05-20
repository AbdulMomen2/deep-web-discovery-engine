"""LangGraph multi-agent system for lead intelligence pipeline.

This module provides two graph types:

1. ReAct Agent (original): Simple tool-calling agent for LinkedIn scraping
2. Lead Intelligence Pipeline: 5-layer multi-agent system for lead qualification

The ReAct agent connects to the MCP server over streamable-HTTP and runs
a standard ReAct loop for interactive LinkedIn scraping.

The Lead Intelligence Pipeline processes scraped data through 5 sequential
analytical layers to produce fully qualified leads with personalized outreach.
"""

from __future__ import annotations

import logging
import os
from typing import AsyncIterator, Dict, Any

from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_openai import ChatOpenAI
from langgraph.prebuilt import create_react_agent
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import StateGraph, END

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Lazy-initialised singletons
# ---------------------------------------------------------------------------

_agent = None
_mcp_client: MultiServerMCPClient | None = None


def _mcp_server_url() -> str:
    url = os.environ.get("MCP_SERVER_URL", "http://127.0.0.1:8002/mcp")
    return url


def _llm() -> ChatOpenAI:
    return ChatOpenAI(
        model=os.environ.get("OPENAI_MODEL", "gpt-4o"),
        temperature=0,
        streaming=True,
    )


async def get_agent():
    """Return the compiled ReAct agent, building it on first call.

    The MCP client is kept open for the lifetime of the process so tool
    calls reuse the same HTTP connection to the MCP server.
    """
    global _agent, _mcp_client

    if _agent is not None:
        return _agent

    mcp_url = _mcp_server_url()
    logger.info("Connecting to LinkedIn MCP server at %s", mcp_url)

    _mcp_client = MultiServerMCPClient(
        {
            "linkedin": {
                "url": mcp_url,
                "transport": "streamable_http",
            }
        }
    )

    tools = await _mcp_client.get_tools()
    logger.info("Loaded %d tools from LinkedIn MCP server", len(tools))
    for t in tools:
        logger.debug("  tool: %s", t.name)

    memory = MemorySaver()

    _agent = create_react_agent(
        model=_llm(),
        tools=tools,
        checkpointer=memory,
        prompt=(
            "You are a LinkedIn research assistant. "
            "You have access to tools that can scrape LinkedIn profiles, "
            "search for people and jobs, read company pages, and manage messages. "
            "Always use the tools to fetch real data before answering. "
            "Be concise and structured in your responses."
        ),
    )

    return _agent


async def close_agent() -> None:
    """Close the MCP client connection on shutdown."""
    global _agent, _mcp_client
    if _mcp_client is not None:
        await _mcp_client.__aexit__(None, None, None)
        _mcp_client = None
    _agent = None


# ---------------------------------------------------------------------------
# Public interface used by the API layer
# ---------------------------------------------------------------------------

async def stream_response(
    message: str,
    thread_id: str,
) -> AsyncIterator[str]:
    """Stream the agent's response token-by-token.

    Yields plain text chunks as they arrive from the LLM.
    Tool calls and intermediate steps are logged but not yielded —
    only the final assistant text reaches the frontend.

    Args:
        message:   The user's message.
        thread_id: Conversation ID — keeps memory isolated per session.
    """
    agent = await get_agent()
    config = {"configurable": {"thread_id": thread_id}}

    async for event in agent.astream_events(
        {"messages": [{"role": "user", "content": message}]},
        config=config,
        version="v2",
    ):
        kind = event.get("event", "")

        # Stream LLM text tokens
        if kind == "on_chat_model_stream":
            chunk = event.get("data", {}).get("chunk")
            if chunk and hasattr(chunk, "content") and chunk.content:
                yield chunk.content

        # Log tool calls for debugging
        elif kind == "on_tool_start":
            tool_name = event.get("name", "unknown")
            logger.debug("Tool call: %s", tool_name)

        elif kind == "on_tool_end":
            tool_name = event.get("name", "unknown")
            logger.debug("Tool done: %s", tool_name)


async def invoke(message: str, thread_id: str) -> str:
    """Non-streaming invoke — returns the full response as a string.

    Useful for programmatic use or when streaming isn't needed.
    """
    agent = await get_agent()
    config = {"configurable": {"thread_id": thread_id}}

    result = await agent.ainvoke(
        {"messages": [{"role": "user", "content": message}]},
        config=config,
    )

    messages = result.get("messages", [])
    if messages:
        last = messages[-1]
        return last.content if hasattr(last, "content") else str(last)
    return ""


# ---------------------------------------------------------------------------
# Lead Intelligence Pipeline (5-layer multi-agent system)
# ---------------------------------------------------------------------------

def build_lead_pipeline() -> StateGraph:
    """Build the 5-layer lead intelligence pipeline graph.
    
    This graph processes scraped LinkedIn data through:
    - Layer 1: Data Normalization & Signal Detection (deterministic)
    - Layer 2: ICP Hard Filter & Signal Scoring (deterministic)
    - Layer 3: Intent Qualifier Agent (AI)
    - Layer 4: Psychological Profiler Agent (AI)
    - Layer 5: Outreach Writer Agent (AI)
    
    Returns:
        Compiled StateGraph ready to process leads
    """
    from pipeline.state import LeadState
    from pipeline.agents.layer1_normalizer import normalizer_node, signal_detector_node
    from pipeline.agents.layer2_scorer import icp_filter_node, signal_scorer_node
    
    graph = StateGraph(LeadState)
    
    # Register Layer 1 nodes (deterministic)
    graph.add_node("normalizer", normalizer_node)
    graph.add_node("signal_detector", signal_detector_node)
    
    # Register Layer 2 nodes (deterministic)
    graph.add_node("icp_filter", icp_filter_node)
    graph.add_node("signal_scorer", signal_scorer_node)
    
    # TODO: Register Layer 3-5 nodes (AI agents)
    # graph.add_node("intent_qualifier", intent_qualifier_node)
    # graph.add_node("psych_profiler", psych_profiler_node)
    # graph.add_node("outreach_writer", outreach_writer_node)
    
    # Archive and nurture queue nodes
    graph.add_node("archive", lambda state: state)
    graph.add_node("nurture_queue", lambda state: state)
    
    # Entry point
    graph.set_entry_point("normalizer")
    
    # Fixed edges for Layer 1 & 2
    graph.add_edge("normalizer", "signal_detector")
    graph.add_edge("signal_detector", "icp_filter")
    
    # Conditional: after ICP filter
    def route_after_icp_filter(state: LeadState) -> str:
        if state.get("should_drop") or not state.get("icp_match"):
            return "drop"
        return "pass"
    
    graph.add_conditional_edges(
        "icp_filter",
        route_after_icp_filter,
        {
            "pass": "signal_scorer",
            "drop": "archive"
        }
    )
    
    # For now, end after scoring (until Layer 3-5 are implemented)
    graph.add_edge("signal_scorer", END)
    graph.add_edge("archive", END)
    graph.add_edge("nurture_queue", END)
    
    return graph.compile()


async def process_lead(
    raw_data: Dict[str, Any],
    source_type: str,
    campaign_config: Dict[str, Any],
    run_id: str = "default",
) -> Dict[str, Any]:
    """Process a single lead through the intelligence pipeline.
    
    Args:
        raw_data: Raw scraped data (profile, post, company, etc.)
        source_type: Type of data source (linkedin_profile, linkedin_post, etc.)
        campaign_config: Campaign configuration with ICP and scoring rules
        run_id: Unique identifier for this pipeline run
        
    Returns:
        Final state after processing through all layers
    """
    from pipeline.state import LeadState
    
    # Initialize state
    initial_state: LeadState = {
        "raw_data": raw_data,
        "source_type": source_type,
        "campaign_config": campaign_config,
        "run_id": run_id,
        "entity": {},
        "signals_raw": [],
        "signals_scored": [],
        "icp_match": False,
        "icp_fail_reason": None,
        "raw_intent_score": 0.0,
        "intent_score": 0,
        "intent_tier": "dropped",
        "intent_reasoning": "",
        "strongest_signal": {},
        "recommended_angle": "",
        "psychological_profile": {},
        "communication_style": "",
        "ego_anchor": "",
        "current_obsession": "",
        "skepticism_level": "",
        "trigger_event": {},
        "outreach_dm1": "",
        "outreach_dm2": "",
        "outreach_dm3": "",
        "outreach_email_subject": "",
        "outreach_email_body": "",
        "outreach_channel": "",
        "should_drop": False,
        "drop_reason": None,
        "errors": [],
        "current_layer": 0,
    }
    
    # Build and run pipeline
    pipeline = build_lead_pipeline()
    result = await pipeline.ainvoke(initial_state)
    
    return result
