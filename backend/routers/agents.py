"""/api/v1/agents — run AI agents with safe server-side tools."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, Field

from core import agents as agent_engine
from core.provider_service import ModelProviderService
from core.security import require_token

router = APIRouter(prefix="/api/v1", tags=["agents"])


class AgentRunRequest(BaseModel):
    agent: str = "custom"
    agent_name: str = "custom"
    input: str = Field(..., min_length=1)
    system_prompt: Optional[str] = None
    preferred_model: Optional[str] = None
    max_steps: int = 4
    use_memory: bool = False


@router.get("/agents")
async def list_agents(_: None = Depends(require_token)):
    return {
        "agents": [
            {"id": k, "name": k.title(), "description": v}
            for k, v in agent_engine.AGENT_TEMPLATES.items()
        ],
        "tools": [{"name": k, "description": v["description"]} for k, v in agent_engine.TOOL_SCHEMAS.items()],
    }


@router.post("/agents/run")
async def run_agent(req: AgentRunRequest, x_user_id: str = Header(default="anonymous")):
    provider = ModelProviderService()
    template = agent_engine.AGENT_TEMPLATES.get(req.agent, agent_engine.AGENT_TEMPLATES.get(req.agent_name, ""))
    system_prompt = req.system_prompt or template or "You are a helpful AI agent. Answer the user's request."
    return await agent_engine.run_agent(
        user_id=x_user_id,
        agent_name=req.agent_name or req.agent,
        system_prompt=system_prompt,
        input_prompt=req.input,
        provider_service=provider,
        preferred_model=req.preferred_model,
        max_steps=req.max_steps,
        use_memory=req.use_memory,
    )