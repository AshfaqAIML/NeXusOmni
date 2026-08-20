"""Lightweight agent engine.

Runs a ReAct-style loop against the configured LLM provider. Tools are
kept safe and server-side only:

- web_search: DuckDuckGo Instant Answer + HTML lite scrape
- read_url:   fetch and extract text from a public URL
- memory:     write a memory

Code execution is intentionally NOT included (arbitrary code execution on
the server is a security risk). Extend TOOLS below with server-side tools.
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional

from core import memory_store

TOOL_SCHEMAS: Dict[str, Dict[str, Any]] = {
    "web_search": {
        "description": "Search the web for a query. Returns short text results.",
        "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
    },
    "read_url": {
        "description": "Fetch and read the text content of a public URL.",
        "parameters": {"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"]},
    },
    "remember": {
        "description": "Save an important fact or preference to long-term memory.",
        "parameters": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]},
    },
}

AGENT_TEMPLATES: Dict[str, str] = {
    "researcher": "You are a thorough research assistant. Search the web, gather facts, and synthesize a clear, cited answer.",
    "analyst": "You are a data analyst. Reason step by step, use web_search for context, and present structured findings.",
    "writer": "You are a professional writer. Produce polished, clearly structured prose for the user's requests.",
    "coder": "You are an expert software engineer. Provide working, idiomatic code with brief explanations.",
}


async def _tool_web_search(query: str) -> str:
    import httpx

    try:
        async with httpx.AsyncClient(timeout=12) as client:
            r = await client.get(
                "https://api.duckduckgo.com/",
                params={"q": query, "format": "json", "no_html": 1, "skip_disambig": 1},
            )
            r.raise_for_status()
            data = r.json()
        parts = []
        abstract = data.get("AbstractText") or data.get("Abstract")
        if abstract:
            parts.append(abstract)
        for topic in data.get("RelatedTopics", [])[:5]:
            text = topic.get("Text")
            if text:
                parts.append(text)
        return "\n".join(parts[:8]) or f"No results for '{query}'."
    except Exception as exc:
        return f"web_search failed: {exc}"


async def _tool_read_url(url: str) -> str:
    import html as htmlmod

    import httpx

    try:
        async with httpx.AsyncClient(timeout=15, follow_redirects=True) as client:
            r = await client.get(url, headers={"User-Agent": "NeXusOmni/1.0"})
            r.raise_for_status()
        text = htmlmod.unescape(re.sub(r"<[^>]+>", " ", r.text))
        text = re.sub(r"\s+", " ", text).strip()
        return text[:6000]
    except Exception as exc:
        return f"read_url failed: {exc}"


async def _tool_remember(user_id: str, text: str) -> str:
    await memory_store.add_memory(user_id, text)
    return "Remembered. Use it in future responses."


async def _execute_tool(name: str, arguments: Dict[str, Any], user_id: str) -> str:
    if name == "web_search":
        return await _tool_web_search(str(arguments.get("query", "")))
    if name == "read_url":
        return await _tool_read_url(str(arguments.get("url", "")))
    if name == "remember":
        return await _tool_remember(user_id, str(arguments.get("text", "")))
    return f"Unknown tool: {name}"


def _parse_tool_call(text: str) -> Optional[Dict[str, Any]]:
    tag = re.search(r"<tool_call>(.*?)</tool_call>", text, re.DOTALL)
    body = tag.group(1) if tag else text
    body = body.strip()
    try:
        data = json.loads(body)
        if isinstance(data, dict) and data.get("name"):
            return {"name": data["name"], "parameters": data.get("parameters", {})}
    except Exception:
        pass
    m = re.search(r'\{\s*"name"\s*:\s*"([^"]+)"\s*,\s*"parameters"\s*:\s*(\{.*?\})\s*\}', body, re.DOTALL)
    if m:
        try:
            return {"name": m.group(1), "parameters": json.loads(m.group(2) or "{}")}
        except Exception:
            pass
    return None


async def run_agent(
    *,
    user_id: str,
    agent_name: str,
    system_prompt: str,
    input_prompt: str,
    provider_service: Any,
    preferred_model: Optional[str] = None,
    max_steps: int = 4,
    use_memory: bool = True,
) -> Dict[str, Any]:
    if provider_service is None or not getattr(provider_service, "enabled", False):
        return {
            "agent": agent_name,
            "result": "[Agent engine not configured: set OPENROUTER_API_KEY / OMNIROUTE_URL / LLM_MOCK=1].",
            "steps": 0,
        }

    tools_block = "\n".join(
        f"- {name}: {schema['description']} (parameters: {json.dumps(schema['parameters'])})"
        for name, schema in TOOL_SCHEMAS.items()
    )
    sys_msg = (
        f"{system_prompt}\n\nYou may call tools when useful. When you need to call a tool output "
        f'JSON: {{"name": "<tool>", "parameters": {{...}}}} wrapped in <tool_call></tool_call> '
        f"tags, or a plain JSON object. After the tool result, continue toward the final answer. "
        f"Tools available:\n{tools_block}\n\nStop when you have answered the user."
    )

    messages: List[Dict] = [{"role": "system", "content": sys_msg}]
    if use_memory:
        memories = await memory_store.retrieve(user_id, input_prompt)
        if memories:
            mem_text = "\n".join(f"- {m['memory_text']}" for m in memories[:5])
            messages.append({"role": "system", "content": f"Relevant memories:\n{mem_text}"})
    messages.append({"role": "user", "content": input_prompt})

    steps = 0
    tool_history: List[Dict] = []
    last_tool_result: Optional[str] = None

    while steps < max_steps:
        steps += 1
        context = messages + tool_history
        if last_tool_result is not None:
            context = context + [{"role": "user", "content": last_tool_result}]

        reply = await provider_service.complete_text(
            messages=context,
            model_id=preferred_model,
            max_tokens=1500,
        )
        tool_call = _parse_tool_call(reply)
        if tool_call is None or tool_call["name"] not in TOOL_SCHEMAS:
            return {"agent": agent_name, "result": reply, "steps": steps, "used_tools": [t.get("name") for t in tool_history]}

        tool_history.append({"role": "assistant", "content": reply})
        tool_result = await _execute_tool(tool_call["name"], tool_call.get("parameters", {}), user_id)
        tool_history.append({"role": "tool", "content": tool_result})
        last_tool_result = f"[Tool {tool_call['name']} result]:\n{tool_result}"

    return {
        "agent": agent_name,
        "result": "Reached max steps without final answer. " + (last_tool_result or ""),
        "steps": steps,
        "used_tools": [t.get("name") for t in tool_history if t.get("role") == "assistant"],
    }