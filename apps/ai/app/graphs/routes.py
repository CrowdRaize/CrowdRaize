from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request

from app.auth import RequestContext, request_context
from app.gateway.service import Gateway
from app.graphs import deal_agent, marketplace_agent

router = APIRouter(prefix="/v1/deals")
Context = Annotated[RequestContext, Depends(request_context)]


@router.post("/agent")
def agent(body: deal_agent.DealAgentRequest, ctx: Context, request: Request) -> dict[str, Any]:
    gateway: Gateway = request.app.state.gateway
    return deal_agent.run(gateway, body, ctx)


marketplace_router = APIRouter(prefix="/v1/graphs")


@marketplace_router.post("/marketplace-agent")
def run_marketplace_agent(body: marketplace_agent.AgentRunRequest, ctx: Context, request: Request) -> dict[str, Any]:
    gateway: Gateway = request.app.state.gateway
    return marketplace_agent.run(gateway, body, ctx)
