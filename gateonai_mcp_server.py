import contextlib
#!/usr/bin/env python3
import asyncio, sys, os, re, logging, uuid, json, datetime, zlib, base64, contextvars
import httpx
from mcp.server import Server
from mcp.server.caching import CacheHint  # 2026-11-26 P2: SDK 2.x (protocol 2026-07-28)
from mcp.types import (Tool, TextContent, CallToolResult, ListToolsResult, Resource, ListResourcesResult,
                       ReadResourceResult, TextResourceContents, ListPromptsResult, EmptyResult)
from pydantic import AnyUrl
try:
    import redis.asyncio as aioredis
except ImportError:  # standalone installs (pip/uvx) do not need Redis
    aioredis = None
import mcp.server.stdio as stdio

logging.basicConfig(level=logging.WARNING)
logger = logging.getLogger("gateonai-mcp")

# Redis (usage stats + resource subscriptions) is used only on the hosted gateonai.com server,
# where the service sets GATEONAI_MCP_REDIS=1. Every tool works without it.
REDIS_ENABLED = aioredis is not None and os.getenv("GATEONAI_MCP_REDIS", "") == "1"

SERVER_VERSION = "2.3.1"  # 2027-01-01: shortlist_tools searches among the tools that pass its filters; clearer errors
# was: SERVER_VERSION = "2.3.0"  # 2026-12-18: MCP App (ui://gateonai/shortlist.html) for shortlist_tools
# was: SERVER_VERSION = "2.2.0"  # 2026-12-18: provenance on answers + shortlist_tools; instructions without "independent"
# was: SERVER_VERSION = "2.1.1"  # 2026-12-03: wording of the public tool texts (no promo words)
# was: SERVER_VERSION = "2.1.0"  # 2026-11-26 P1d: + 8 read-only tools (one per site service), optional inputs on 3 tools
SERVER_INSTRUCTIONS = ("GateOnAI (www.gateonai.com), the AI Decision Platform for Business: what AI companies say about their tools, with the source and the date. A European directory of AI tools, made in Patras, Greece (EU) and hosted in Paris, France (EU). Tool descriptions are written from each provider's own website. GDPR and EU-hosting entries quote what the provider states on its own page, with the source and the check date: they are provider statements, not certifications. For a question such as 'Which AI tools for a task have a provider that states EU data hosting?' use shortlist_tools with eu_hosting_stated: it gives the sentence, the source and the date. GateOnAI lists the pricing model only (free, freemium, free trial, paid), never prices. Compatible tools and pipelines are possible hand-overs based on input and output types, not confirmed integrations. Every tool here is read-only.")

# One typed output contract for every tool (2026-09-28). call_tool() fills structuredContent
# from the final text in ONE place, so no tool can drift from it; the text content is unchanged
# for clients that do not read structured output.
OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "tool": {"type": "string", "description": "Name of the tool that produced this result"},
        "markdown": {"type": "string", "description": "The full result as Markdown (same as the text content), including GateOnAI's disclaimer"},
        "links": {"type": "array", "items": {"type": "string"}, "description": "gateonai.com URLs referenced in the result, in order of appearance"},
        "is_error": {"type": "boolean", "description": "True if the tool could not complete the request"},
        "provenance": {"type": "array", "description": "2026-12-18: where the facts come from: url, type (provider_site, provider_statement, registry, gateonai_rule), label, checked_at (YYYY-MM-DD or null). Provider statements are not checks by GateOnAI.", "items": {"type": "object", "properties": {"url": {"type": "string"}, "type": {"type": "string"}, "label": {"type": "string"}, "checked_at": {"type": ["string", "null"]}}, "required": ["url", "type"]}},
        "shortlist": {"type": "object", "description": "2026-12-18 shortlist_tools only: title, filters, note, empty"},
        "items": {"type": "array", "items": {"type": "object"}, "description": "2026-12-18 shortlist_tools only: name, slug, pricing, tagline, reasons, url (data for the MCP App view)"},
    },
    "required": ["tool", "markdown", "links", "is_error"],
    "additionalProperties": False,
}
_LINK_RE = re.compile(r"https://www\.gateonai\.com[^\s)\]>\"'`]*")  # bump here for every release (also pyproject.toml)

BASE_URL = "https://www.gateonai.com"
API_BASE = f"{BASE_URL}/api"
TIMEOUT  = 15.0
HEADERS  = {"User-Agent": "GateOnAI-MCP/1.0", "Accept": "application/json"}

async def _once_more(send):
    """The answer of send(); after a "too many requests" or a short outage, one more try a second later (2026-12-29)."""
    r = await send()
    if r.status_code in (429, 502, 503):
        await asyncio.sleep(1.2)
        r = await send()
    r.raise_for_status()
    return r.json()

async def _get(path, params=None):
    async with httpx.AsyncClient(timeout=TIMEOUT, headers=HEADERS) as c:
        return await _once_more(lambda: c.get(f"{API_BASE}{path}", params=params or {}))

def _why_failed(e):
    """What went wrong and what to do next, in words a person can use (2026-12-29: it was the raw HTTP error)."""
    if isinstance(e, httpx.TimeoutException):
        return "the GateOnAI API did not respond in time, please try again"
    if isinstance(e, httpx.HTTPStatusError):
        code = e.response.status_code
        if code == 404:
            return ("nothing with this name or slug on GateOnAI. Use search_ai_tools to find the slug of a tool, "
                    "or browse_categories for the slugs of the categories")
        if code == 400:
            return "GateOnAI could not read this request. Search words need 3 to 300 characters; check the other values too"
        if code == 429:
            return "too many requests at the moment, please try again in a few seconds"
        return "the GateOnAI API has a problem at the moment, please try again in a minute"
    if isinstance(e, httpx.HTTPError):
        return "the GateOnAI API could not be reached, please try again"
    return str(e) or type(e).__name__

def _board_share_link(title, steps, is_workflow):
    """Share link that CONTAINS the board (2026-10-02; same v1 format as the website's utils/boardLink.js).
    Nothing is stored on GateOnAI's servers, and the part after '#' is never sent to any server when opened."""
    payload = {"v": 1, "t": title[:80],
               "b": [[s["slug"], 80 + i * 300, 220, f"Step {i + 1}: {s.get('action_label') or s.get('name') or ''}"[:200]] for i, s in enumerate(steps)],
               "c": [[i - 1, i] for i in range(1, len(steps))] if is_workflow else []}
    c = zlib.compressobj(9, zlib.DEFLATED, -15)
    raw = c.compress(json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode()) + c.flush()
    return f"{BASE_URL}/workbench/view#b=z." + base64.urlsafe_b64encode(raw).decode().rstrip("=")


async def _post(path, body):
    async with httpx.AsyncClient(timeout=TIMEOUT, headers=HEADERS) as c:
        return await _once_more(lambda: c.post(f"{API_BASE}{path}", json=body))

WORKFLOW_TIMEOUT = 45.0  # /workflow-ai/ plans steps with Groq for uncached goals; can exceed 15 s (2026-09-28)

async def _post_slow(path, body):
    async with httpx.AsyncClient(timeout=WORKFLOW_TIMEOUT, headers=HEADERS) as c:
        r = await c.post(f"{API_BASE}{path}", json=body)
        r.raise_for_status(); return r.json()

_PLAN_LOCK = asyncio.Lock()


async def _plan_workflow(goal):
    """A plan from /workflow-ai/, or None when the planner is busy. The site plans one goal at a time; a second one that
    arrives meanwhile gets a general chain for a guessed profession (engine guided_v2_chain), which does not fit the
    goal. So plans wait for each other here, a general chain is asked again, and it is never shown as the plan."""
    for wait in (0, 4, 8):
        if wait:
            await asyncio.sleep(wait)
        try:
            await asyncio.wait_for(_PLAN_LOCK.acquire(), 60)
        except asyncio.TimeoutError:
            return None
        try:
            d = await _post_slow("/workflow-ai/", {"query": goal})
        finally:
            _PLAN_LOCK.release()
        if d.get("planner_busy") == "limit":
            return None  # no answers left for now: asking again does not help
        if d.get("engine") != "guided_v2_chain" or d.get("needs_clarification"):
            return d
    return None


_PLAN_BUSY = ("GateOnAI's workflow planner is busy or has reached its limit for now, so there is no plan for this goal yet. "
              "Please try again later today. Meanwhile shortlist_tools finds tools for one step, and get_workflow_template has ready plans by profession.")


def _missing_lines(d):
    """The steps of the plan for which no listed tool fits (2026-12-30: they were left out without a word)."""
    m = d.get("missing_steps") or []
    if not m:
        return []
    return ["**No listed tool fits " + ("this step" if len(m) == 1 else "these steps") + ":**"] + [
        f"- {s.get('action_label', '')}: {s.get('purpose', '')}" for s in m] + [
        "Nothing else was put in its place. search_ai_tools can look with other words.", ""]


def _plan_question(d, name):
    opts = ", ".join(o.get("label", "") for o in (d.get("clarification_options") or []))
    return (f"The goal is too broad to build a workflow. {d.get('clarification_question', '')} Options: {opts}. "
            f"Call {name} again with a more specific goal.")


def _fmt(t, v=False):
    lines = [f"**{t.get('name','?')}** ({t.get('pricing_type','?')})"]
    if t.get('tagline'): lines.append(f"  {t['tagline']}")
    if t.get('category_name'): lines.append(f"  Category: {t['category_name']}")
    if t.get('gateonai_score'): lines.append(f"  Score: {t['gateonai_score']}/100")
    tags = " · ".join(filter(None,["GDPR info (provider page)" if t.get('gdpr_compliant') else "","EU hosting stated (provider)" if t.get('eu_hosted') else ""]))
    if tags: lines.append(f"  {tags}")
    slug = t.get('slug','')
    if slug: lines.append(f"  → {BASE_URL}/tools/{slug}")
    if v:
        if t.get('best_for'): lines.append(f"  Best for: {t['best_for']}")
        if t.get('pros'):
            p = t['pros'] if isinstance(t['pros'],str) else " | ".join(t['pros'][:3])
            lines.append(f"  Pros: {p}")
    return "\n".join(lines)

# 2026-11-26 P2: `server` is built after the handlers (SDK 2.x takes them as Server(on_*=...)), see the end.

# ── Usage analytics (George's own dashboard, not a third-party metering
# service - built after declining an outside MCP-metering vendor pitch) ──
# Simple, strictly non-personal counters: which tool was called, how many
# times, per day, plus lifetime totals per tool. No IPs, no session or
# client identifiers, nothing that could tie a call to a specific person
# or organisation - purely aggregate usage volume, so George can see
# genuine demand before deciding whether the MCP server is popular enough
# to ever be worth building anything further around (rate limiting,
# per-caller quotas, eventually paid tiers if it ever made sense) - all
# decisions he can make with real data instead of guessing.
_stats_redis = None

async def _get_stats_redis():
    global _stats_redis
    if _stats_redis is None:
        _stats_redis = aioredis.from_url("redis://127.0.0.1:6379/1")
    return _stats_redis

def _client_label(ctx) -> str:
    """2026-10-12: a short, non-personal label for the calling program ("claude-ai", "python-httpx"...), for
    usage stats only. clientInfo.name if the client sent one, else the first word of the User-Agent. Cut at the
    first / ( ; @ or space, only [a-z0-9._-], max 32 chars: never an IP, a full User-Agent or an e-mail."""
    raw = ""
    try:
        cp = getattr(getattr(ctx, "session", None), "client_params", None)
        info = getattr(cp, "client_info", None)
        raw = (getattr(info, "name", "") or "").strip()
        if not raw:
            req = getattr(ctx, "request", None)
            ua = (req.headers.get("user-agent", "") if req is not None else "") or ""
            m = re.search(r"compatible;\s*([^;)]+)", ua, re.I)
            raw = (m.group(1) if m else ua).strip()
            prods = re.findall(r"([A-Za-z][A-Za-z0-9._-]*)/[0-9]", raw)
            if len(prods) > 1 and prods[0].lower() == "python":  # "Python/3.11 aiohttp/3.14" -> aiohttp
                raw = prods[1]
    except Exception:
        raw = ""
    label = re.split(r"[/(;@\s]", raw.lower(), maxsplit=1)[0] if raw else ""
    label = re.sub(r"[^a-z0-9._-]", "", label)[:32]
    return label if label.strip("-._") else "no-user-agent"


# 2026-10-29: only the real tools are counted. Any other name (registry probes such as
# __mcpcheckup_probe_nonexistent_tool__ or __verifymcp_auth_probe_<random>__) goes to ONE counter "_invalid",
# kept out of "_total" and known_tools, so random names no longer create new keys. Our own check scripts
# (client label "gateonai-...") are not counted at all.
_COUNTED_TOOLS = frozenset({
    "search_ai_tools",
    "get_ai_workflow",
    "compare_ai_tools",
    "get_tool_details",
    "get_trending_tools",
    "get_eu_gdpr_tools",
    "get_prompts_for_profession",
    "get_site_stats",
    "get_compatible_tools",
    "find_ai_pipeline",
    "whats_new",
    "find_similar_by_philosophy",
    "get_market_landscape",
    "match_prompt_to_task",
    "get_workflow_template",
    "build_workflow_board",
    "analyze_ai_stack",
    # 2026-11-26 P1d
    "browse_categories", "find_tools_for_task", "get_alternatives", "get_ai_stack_page",
    "get_stack_for_role", "get_best_for", "read_guides", "get_community_workflows",
    "shortlist_tools",  # 2026-12-18
})


async def _record_invalid_call(client: str) -> None:
    try:
        r = await _get_stats_redis()
        today = datetime.date.today().isoformat()
        month_key = today[:7]
        pipe = r.pipeline()
        pipe.incr(f"mcp:stats:daily:{today}:_invalid")
        pipe.expire(f"mcp:stats:daily:{today}:_invalid", 90 * 86400)
        pipe.incr(f"mcp:stats:monthly:{month_key}:_invalid")
        pipe.incr("mcp:stats:lifetime:_invalid")
        pipe.hincrby(f"mcp:stats:clients:monthly:{month_key}", f"{client}|_invalid", 1)
        await pipe.execute()
    except Exception as e:
        logger.warning(f"MCP usage stats recording failed (non-fatal): {e}")


async def _record_tool_call(name: str, client: str = "unknown") -> None:
    if not REDIS_ENABLED:
        return
    if client.startswith("gateonai-"):  # our own scripts, e.g. /root/compare_search.py
        return
    if name not in _COUNTED_TOOLS:
        await _record_invalid_call(client)
        return
    """Fire-and-forget usage counter increment. Never raises - a stats
    recording failure must never be allowed to break the actual tool
    call it's trying to measure."""
    try:
        r = await _get_stats_redis()
        today = datetime.date.today().isoformat()
        pipe = r.pipeline()
        # Per-day, per-tool call count - 90 day TTL, enough for meaningful
        # trend history without keys accumulating forever.
        pipe.incr(f"mcp:stats:daily:{today}:{name}")
        pipe.expire(f"mcp:stats:daily:{today}:{name}", 90 * 86400)
        # Per-day total across all tools combined.
        pipe.incr(f"mcp:stats:daily:{today}:_total")
        pipe.expire(f"mcp:stats:daily:{today}:_total", 90 * 86400)
        # Permanent monthly counters (no expiry) - daily counters only
        # keep 90 days of history, which isn't enough for genuine
        # month/year views over time. These accumulate indefinitely so
        # the dashboard can show real month and year history as it
        # builds up, not just a recent window.
        month_key = today[:7]  # "YYYY-MM"
        pipe.incr(f"mcp:stats:monthly:{month_key}:{name}")
        pipe.incr(f"mcp:stats:monthly:{month_key}:_total")
        pipe.sadd("mcp:stats:known_months", month_key)
        # Lifetime total per tool - no expiry, this is the running total.
        pipe.incr(f"mcp:stats:lifetime:{name}")
        pipe.incr("mcp:stats:lifetime:_total")
        # Track which tools have ever actually been called, for the
        # dashboard to know the full set of names to show (including
        # ones with zero calls today).
        pipe.sadd("mcp:stats:known_tools", name)
        # Record first-seen / last-seen timestamps for this tool.
        now_iso = datetime.datetime.utcnow().isoformat()
        pipe.setnx(f"mcp:stats:first_seen:{name}", now_iso)
        # 2026-10-12: which client made the call (short label only, see _client_label)
        pipe.hincrby(f"mcp:stats:clients:daily:{today}", client, 1)
        pipe.expire(f"mcp:stats:clients:daily:{today}", 90 * 86400)
        pipe.hincrby(f"mcp:stats:clients:monthly:{month_key}", f"{client}|{name}", 1)
        pipe.set(f"mcp:stats:last_seen:{name}", now_iso)
        await pipe.execute()
    except Exception as e:
        logger.warning(f"MCP usage stats recording failed (non-fatal): {e}")

# ── Live resource subscriptions (push notifications over SSE) ──────────
# In-memory registry: resource URI string -> set of active ServerSession
# objects currently subscribed to it. Lives only inside this single
# process (systemd service), which is fine since MCP subscriptions are
# inherently tied to a live, open session/connection anyway - there is
# no durable "notify me even if I'm offline" concept in MCP itself.
_subscriptions: dict[str, set] = {}

AVAILABLE_RESOURCES = [
    Resource(
        uri="gateonai://tools/new",
        name="Newly Approved AI Tools",
        description=(
            "Live feed of AI tools newly approved on GateOnAI. Subscribe to "
            "this resource to receive a push notification the moment a new "
            "tool is approved on GateOnAI."
        ),
        mimeType="application/json",
    ),
    Resource(  # 2026-12-18 MCP App view for shortlist_tools (no outside requests, default CSP)
        uri="ui://gateonai/shortlist.html",
        name="GateOnAI shortlist view",
        description="Interactive view of a shortlist_tools result: tools, reasons and sources.",
        mimeType="text/html;profile=mcp-app",
    ),
]


async def list_resources(ctx, params):
    return ListResourcesResult(resources=AVAILABLE_RESOURCES)


async def read_resource(ctx, params):
    uri = str(params.uri)
    if uri == "gateonai://tools/new":
        data = await _get("/tools/", {"ordering": "-id", "limit": 10})
        return ReadResourceResult(contents=[TextResourceContents(uri=uri, mimeType="application/json",
                                                                 text=json.dumps(data.get("results", []), indent=2))],
                                  ttlMs=300000, cacheScope="public")  # 2026-11-26 P2: fresh for 5 min
    if uri == SHORTLIST_UI_URI:  # 2026-12-18 MCP App view
        return ReadResourceResult(contents=[TextResourceContents(uri=uri, mimeType=SHORTLIST_UI_MIME, text=SHORTLIST_HTML,
                                                                 **{"_meta": {"ui": {"prefersBorder": True}}})],
                                  ttlMs=3600000, cacheScope="public")
    raise ValueError(f"Unknown resource URI: {uri}")


async def subscribe_resource(ctx, params):  # 2025 SSE / session clients (2026 stateless HTTP has no push channel)
    uri = str(params.uri); session = ctx.session
    _subscriptions.setdefault(str(uri), set()).add(session)
    logger.warning(f"MCP client subscribed to {uri} (now {len(_subscriptions[str(uri)])} subscriber(s))")
    return EmptyResult()


async def unsubscribe_resource(ctx, params):
    uri = str(params.uri); session = ctx.session
    _subscriptions.get(str(uri), set()).discard(session)
    logger.warning(f"MCP client unsubscribed from {uri}")
    return EmptyResult()


async def _redis_subscription_listener():
    if not REDIS_ENABLED:
        return
    """
    Background task: listens on Redis pub/sub for events published by the
    Django/Celery side (e.g. when the scout-new-ai-tools task approves a
    new tool), then pushes a resources/updated notification to every
    currently-subscribed SSE session for the matching resource URI.
    Runs for the lifetime of the MCP server process.
    """
    channel_to_uri = {"gateonai:mcp:new_tool": "gateonai://tools/new"}
    while True:
        try:
            redis_client = aioredis.from_url("redis://127.0.0.1:6379/1")
            pubsub = redis_client.pubsub()
            await pubsub.subscribe(*channel_to_uri.keys())
            logger.warning(f"MCP Redis subscription listener connected, watching: {list(channel_to_uri.keys())}")
            async for message in pubsub.listen():
                if message.get("type") != "message":
                    continue
                channel = message["channel"]
                channel = channel.decode() if isinstance(channel, bytes) else channel
                uri = channel_to_uri.get(channel)
                if not uri:
                    continue
                sessions = _subscriptions.get(uri, set())
                if not sessions:
                    continue
                dead = set()
                for session in list(sessions):
                    try:
                        await session.send_resource_updated(uri)
                    except Exception:
                        dead.add(session)
                for d in dead:
                    sessions.discard(d)
                logger.warning(f"Pushed resources/updated for {uri} to {len(sessions)} subscriber(s)")
        except Exception as e:
            logger.warning(f"MCP Redis listener error, retrying in 5s: {e}")
            await asyncio.sleep(5)

# ── Site figures (2026-10-16) ─────────────────────────────────────────────
# Every figure shown by this server is read live from the GateOnAI API. If a call fails, the last value
# actually read is shown with the date it was read; a figure never read since the server started is left
# out. No numbers are written in the code (the old fallbacks 2,886 / 4,100,000 / 19,686 / 57 / 2,627 / 45
# were from August and had drifted).
_LAST = {}  # key -> (value, "YYYY-MM-DD" when it was read)


async def _read_stats():
    """Read the live figures and remember each one with its date. Returns the keys read in THIS call."""
    fresh = set()
    sources = [
        ("/homepage/", [("tools", lambda d: d["stats"]["tools_count"]),
                        ("connections", lambda d: d["stats"]["connections_count"]),
                        ("categories", lambda d: d["stats"]["categories_count"])]),
        ("/prompts/stats/", [("prompts", lambda d: d["total_prompts"]),
                             ("professions", lambda d: d["total_professions"])]),
        ("/workflows/dynamic/", [("workflows", lambda d: d["total"])]),
    ]
    for path, keys in sources:
        try:
            d = await _get(path)
        except Exception:
            continue
        for key, read in keys:
            try:
                v = read(d)
            except Exception:
                continue
            if isinstance(v, int) and not isinstance(v, bool) and v > 0:
                _LAST[key] = (v, datetime.date.today().isoformat())
                fresh.add(key)
    return fresh


def _fig(fresh, key):
    """'2,870' (read now), '2,870 (as of 2026-10-16)' (last value read), or None (never read)."""
    if key not in _LAST:
        return None
    v, day = _LAST[key]
    return f"{v:,}" if key in fresh else f"{v:,} (as of {day})"


async def _list_tools_raw():
    fresh = await _read_stats()

    def N(key):  # "2,870 " or "" - for the descriptions below
        f = _fig(fresh, key)
        return f"{f} " if f else ""
    _graph_note = f" The graph has {N('connections')}computed connections." if N('connections') else ""
    return ListToolsResult(tools=[
        Tool(
            name="search_ai_tools",
            title="Search AI Tools",
            annotations={"readOnlyHint": True, "openWorldHint": True, "destructiveHint": False, "idempotentHint": True},
            description=f"Search GateOnAI's database of {N('tools')}listed AI tools. Find tools by name, use case, category, pricing model, or GDPR info on the provider's page. Returns tool names, descriptions, pricing, GateOnAI scores, and direct URLs.",
            inputSchema={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search term — tool name, use case, or description. Examples: 'video editing', 'code assistant', 'ChatGPT alternatives'"},
                    "category": {"type": "string", "description": "Filter by category slug. Examples: 'writing-assistant', 'development', 'image-generation', 'video-creation', 'marketing'"},
                    "pricing": {"type": "string", "enum": ["free", "freemium", "paid", "free_trial"], "description": "Filter by pricing model: free, freemium, paid, or free_trial"},
                    "gdpr_only": {"type": "boolean", "description": "Set to true to return only tools whose provider pages refer to the GDPR"},
                    "eu_hosted_only": {"type": "boolean", "description": "Set to true to return only tools whose providers state EU hosting"},
                    "limit": {"type": "integer", "default": 10, "description": "Number of results to return (default: 10, max: 24)"}
                },
                "required": ["query"]
            },
        ),
        Tool(
            name="get_ai_workflow",
            title="Get AI Workflow",
            annotations={"readOnlyHint": True, "openWorldHint": True, "destructiveHint": False, "idempotentHint": True},
            description=f"Generate a step-by-step AI workflow for any profession, role, or business task. Uses GateOnAI's compatibility graph of {N('connections')}computed tool connections to suggest a tool sequence. The goal text may be sent to an AI model provider (Groq) to plan the steps, and may be kept with its result for up to 6 hours.",
            inputSchema={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Describe your role, profession, or goal. Examples: 'freelance graphic designer building a client workflow', 'startup founder automating customer support', 'marketing manager creating YouTube content'"}
                },
                "required": ["query"]
            },
        ),
        Tool(
            name="compare_ai_tools",
            title="Compare AI Tools",
            annotations={"readOnlyHint": True, "openWorldHint": True, "destructiveHint": False, "idempotentHint": True},
            description="Compare two or three AI tools side by side from GateOnAI data: pricing model, category, GateOnAI Score, pros and cons. GateOnAI does not pick a winner. The GateOnAI Score follows GateOnAI's own automatic method, not a universal ranking.",
            inputSchema={
                "type": "object",
                "properties": {
                    "tool1_slug": {"type": "string", "description": "URL slug of the first tool to compare. Examples: 'chatgpt', 'claude', 'midjourney', 'jasper'"},
                    "tool2_slug": {"type": "string", "description": "URL slug of the second tool to compare. Examples: 'google-gemini', 'dall-e-3', 'elevenlabs', 'notion'"},
                    "tool3_slug": {"type": "string", "description": "Optional third tool slug for a 3-way comparison (e.g. 'perplexity')"},
                },
                "required": ["tool1_slug", "tool2_slug"]
            },
        ),
        Tool(
            name="get_tool_details",
            title="Get Tool Details",
            annotations={"readOnlyHint": True, "openWorldHint": True, "destructiveHint": False, "idempotentHint": True},
            description="Get comprehensive details about a specific AI tool by its URL slug. Returns the description, pricing model, GateOnAI Score breakdown, pros and cons, GDPR / EU-hosting statements from the provider's own page, and FAQ.",
            inputSchema={
                "type": "object",
                "properties": {
                    "slug": {"type": "string", "description": "URL slug of the AI tool. Examples: 'chatgpt', 'midjourney', 'notion', 'github-copilot', 'claude'"}
                },
                "required": ["slug"]
            },
        ),
        Tool(
            name="get_trending_tools",
            title="Get Trending Tools",
            annotations={"readOnlyHint": True, "openWorldHint": True, "destructiveHint": False, "idempotentHint": False},
            description="Get AI tools that are trending on GateOnAI by a fixed rule: at least 3 clicks to the tool's own website from GateOnAI visitors in the last 7 days (bots not counted). The list can be short or empty; the answer then says so.",
            inputSchema={
                "type": "object",
                "properties": {
                    "limit": {"type": "integer", "default": 10, "description": "Number of trending tools to return (default: 10, max: 20)"}
                }
            },
        ),
        Tool(
            name="get_eu_gdpr_tools",
            title="Get EU and GDPR Tools",
            annotations={"readOnlyHint": True, "openWorldHint": True, "destructiveHint": False, "idempotentHint": True},
            description="Find AI tools whose providers, on their own websites, refer to the GDPR or state EU data hosting. Each result quotes the provider's own sentence, links the source page and gives the date of GateOnAI's automatic check (about monthly). These are provider statements, not an audit, verification or certification by GateOnAI - check the provider's current documents before relying on them.",
            inputSchema={
                "type": "object",
                "properties": {
                    "standard": {"type": "string", "enum": ["gdpr", "eu_hosted"], "default": "gdpr", "description": "Which statement: 'gdpr' for tools whose provider pages refer to the GDPR, 'eu_hosted' for tools whose providers state EU hosting"},
                    "query": {"type": "string", "description": "Optional: words to match in the tool name or tagline, e.g. 'transcription' or 'chatbot'"},
                    "category": {"type": "string", "description": "Optional category filter. Examples: 'writing-assistant', 'development', 'marketing', 'legal-ai'"},
                    "limit": {"type": "integer", "default": 10, "description": "Number of results to return (default: 10, max: 24)"}
                }
            },
        ),
        Tool(
            name="get_prompts_for_profession",
            title="Get Prompts for Profession",
            annotations={"readOnlyHint": True, "openWorldHint": True, "destructiveHint": False, "idempotentHint": True},
            description=f"Get ready-to-use AI prompts for a specific profession from GateOnAI's library of {N('prompts')}prompts across {N('professions')}professions. Works with ChatGPT, Claude, Gemini, and other LLMs.",
            inputSchema={
                "type": "object",
                "properties": {
                    "profession": {"type": "string", "description": "Profession slug. Examples: 'marketer', 'software-developer', 'designer', 'writer', 'content-creator', 'photographer', 'teacher', 'lawyer', 'doctor', 'entrepreneur'"},
                    "limit": {"type": "integer", "default": 5, "description": "Number of prompts to return (default: 5, max: 20)"}
                },
                "required": ["profession"]
            },
        ),
        Tool(
            name="get_site_stats",
            title="Get Site Statistics",
            annotations={"readOnlyHint": True, "openWorldHint": False, "destructiveHint": False, "idempotentHint": True},
            description="Get current live statistics about the GateOnAI platform including total listed tools, categories, tool compatibility connections, and prompt library size.",
            inputSchema={
                "type": "object",
                "properties": {}
            },
        ),
        Tool(
            name="get_compatible_tools",
            title="Get Compatible AI Tools",
            annotations={"readOnlyHint": True, "openWorldHint": True, "destructiveHint": False, "idempotentHint": True},
            description=f"Find AI tools that may connect with a given tool, based on GateOnAI's IO-Compatibility Graph - computed automatically by matching the input/output content types (text, image, audio, video, code, etc.) that GateOnAI assigns to each tool. The tags are assigned automatically and can be wrong; connections are not tested. Answers questions like 'what tools work well with ChatGPT' or 'what can I feed ChatGPT's output into'.{_graph_note}",
            inputSchema={
                "type": "object",
                "properties": {
                    "slug": {"type": "string", "description": "URL slug of the AI tool to find connections for. Examples: 'chatgpt', 'midjourney', 'claude'"},
                    "limit": {"type": "integer", "default": 8, "description": "Number of connected tools to return (default: 8, max: 20)"}
                },
                "required": ["slug"]
            },
        ),
        Tool(
            name="find_ai_pipeline",
            title="Find AI Tool Pipeline (Input to Output)",
            annotations={"readOnlyHint": True, "openWorldHint": True, "destructiveHint": False, "idempotentHint": False},
            description="Find a computed sequence of AI tools that gets you from one type of content to another - e.g. audio to a finished blog post, or a single image to a full video. Powered by GateOnAI's IO-Compatibility Graph combined with a PostgreSQL recursive path-finding engine (not an LLM improvising) - each step is a listed tool whose tagged output type matches the next tool's tagged input type. The tags are assigned automatically and the pipelines are not tested. Returns multiple ranked alternative pipelines, each scored on tool quality and path length, so you can compare a fast 2-step option against a more thorough 4-step one. Valid content types: text, image, audio, video, data, url, code, pdf, email, social_post, prompt, file.",
            inputSchema={
                "type": "object",
                "properties": {
                    "start_type": {"type": "string", "enum": ["text","image","audio","video","data","url","code","pdf","email","social_post","prompt","file"], "description": "The type of content you are starting with"},
                    "goal_type": {"type": "string", "enum": ["text","image","audio","video","data","url","code","pdf","email","social_post","prompt","file"], "description": "The type of content you want to end up with"},
                    "max_steps": {"type": "integer", "default": 4, "description": "Maximum number of tools in the chain (2-6, default 4)"},
                    "alternatives": {"type": "integer", "default": 3, "description": "Number of alternative pipelines to return (1-5, default 3)"},
                    "free_only": {"type": "boolean", "default": False, "description": "If true, only return pipelines where every single tool in the chain is free or freemium"},
                },
                "required": ["start_type", "goal_type"]
            },
        ),
        Tool(
            name="whats_new",
            title="What's New on GateOnAI",
            annotations={"readOnlyHint": True, "openWorldHint": True, "destructiveHint": False, "idempotentHint": False},
            description="See AI tools recently added to GateOnAI - based on the dates the tools were added, not a guess or a static list. Optionally filter by category. Useful for staying current on new tool launches or checking what's new in a specific space (e.g. new AI Agents tools this week).",
            inputSchema={
                "type": "object",
                "properties": {
                    "days": {"type": "integer", "default": 7, "description": "How many days back to look (1-30, default 7)"},
                    "category": {"type": "string", "description": "Optional category slug to filter by, e.g. 'ai-agents', 'marketing', 'design'. Omit to see all categories."},
                },
                "required": []
            },
        ),
        Tool(
            name="find_similar_by_philosophy",
            title="Find Conceptually Similar AI Tools",
            annotations={"readOnlyHint": True, "openWorldHint": True, "destructiveHint": False, "idempotentHint": True},
            description="Find AI tools whose name and tagline are close in meaning to those of a given tool, by semantic embedding similarity (MiniLM), not by shared category or by input/output types. Answers questions like 'which tools are like X'.",
            inputSchema={
                "type": "object",
                "properties": {
                    "slug": {"type": "string", "description": "URL slug of the AI tool to find similar tools for. Examples: 'chatgpt', 'midjourney', 'notion'"},
                    "limit": {"type": "integer", "default": 8, "description": "Number of similar tools to return (default: 8, max: 20)"}
                },
                "required": ["slug"]
            },
        ),
        Tool(
            name="get_market_landscape",
            title="Get AI Category Market Landscape",
            annotations={"readOnlyHint": True, "openWorldHint": True, "destructiveHint": False, "idempotentHint": True},
            description="A computed statistical snapshot of one GateOnAI category: live tool count, GateOnAI Score distribution (average/median/min/max) and current top-scoring tools. Every number is computed directly from live catalog data at request time - never a prediction, estimate, or industry-wide claim beyond what GateOnAI itself catalogs.",
            inputSchema={
                "type": "object",
                "properties": {
                    "category": {"type": "string", "description": "Category slug, e.g. 'ai-agents', 'design', 'marketing', 'writing-assistant'. An unknown slug returns an error message."},
                },
                "required": ["category"]
            },
        ),
        Tool(
            name="match_prompt_to_task",
            title="Match a Prompt to My Task",
            annotations={"readOnlyHint": True, "openWorldHint": True, "destructiveHint": False, "idempotentHint": False},
            description="Given a free-text description of a task (e.g. 'write a cold email to a client'), finds the closest existing prompt(s) from GateOnAI's prompt library using BM25 full-text search - not a semantic guess or an invented relevance score. Each result includes the actual prompt text, which tool it's designed for, and the profession it comes from.",
            inputSchema={
                "type": "object",
                "properties": {
                    "task": {"type": "string", "description": "Free-text description of the task, e.g. 'write a cold email to a client' or 'summarize a legal contract'"},
                    "limit": {"type": "integer", "default": 5, "description": "Number of matching prompts to return (1-10, default 5)"},
                },
                "required": ["task"]
            },
        ),
        Tool(
            name="get_workflow_template",
            title="Get Pre-Built Workflow Template",
            annotations={"readOnlyHint": True, "openWorldHint": True, "destructiveHint": False, "idempotentHint": True},
            description=f"Get one of GateOnAI's {N('workflows')}pre-built, ready-made AI workflows for a specific profession - a deterministic, ordered sequence of steps each matched to a tool by category and GateOnAI Score, regenerated live from current tool data. It returns an existing template for a known profession and does not generate a new plan from free text.",
            inputSchema={
                "type": "object",
                "properties": {
                    "profession": {"type": "string", "description": "Profession slug. Examples: 'blogger', 'general-contractor', 'marketing-manager', 'software-developer', '3d-artist'. A job title in words is matched to the closest template."}
                },
                "required": ["profession"]
            },
        ),
        Tool(
            name="build_workflow_board",
            title="Build AI Workflow Board",
            annotations={"readOnlyHint": True, "openWorldHint": True, "destructiveHint": False, "idempotentHint": False},
            description="Turn a goal described in plain language into a GateOnAI Workbench board: tools from the GateOnAI catalog, connected step by step when they form a workflow. Returns the steps and a share link that contains the board itself; GateOnAI does not store the board. The goal text may be sent to an AI model provider (Groq) to plan the steps, and may be kept with its result for up to 6 hours. The user can open the link, clone the board into their own Workbench and share it. The board is a visual workflow that can be opened and edited.",
            inputSchema={
                "type": "object",
                "properties": {
                    "goal": {"type": "string", "description": "What the user wants to achieve, e.g. 'turn podcast episodes into blog posts and short social clips'"},
                },
                "required": ["goal"],
            },
        ),
        Tool(
            name="analyze_ai_stack",
            title="Analyze AI Tool Stack",
            annotations={"readOnlyHint": True, "openWorldHint": True, "destructiveHint": False, "idempotentHint": True},
            description="Automated observations about a set of AI tools (2-40 GateOnAI tool slugs): tools not currently listed, category overlaps, data connections in GateOnAI's IO-compatibility graph, and (My AI Stack DNA) what the stack can make together by input/output type, output types none of the tools gives with the highest-scored tools that could fill them, tools with identical inputs and outputs, and facts (EU hosting stated by the provider, listed MCP server). A connection means one tool gives out a type the other takes in (GateOnAI tags), not a confirmed integration. Observations from GateOnAI data only - not recommendations and not judgments about any provider.",
            inputSchema={
                "type": "object",
                "properties": {
                    "tool_slugs": {"type": "array", "items": {"type": "string"}, "minItems": 2, "maxItems": 40, "description": "GateOnAI tool slugs, e.g. ['chatgpt', 'elevenlabs', 'opus-clip'] (slugs appear in search results and tool URLs)"},
                },
                "required": ["tool_slugs"],
            },
        ),
    ])

# ── Prompts (1.4.2): ready-made starting points; clients show them as commands (e.g. "/" in Claude Desktop) ──
from mcp.types import GetPromptResult, Prompt, PromptArgument, PromptMessage

PROMPTS = {
    "find_ai_tool": (
        "Find AI tools for a task: search GateOnAI, compare the closest candidates and explain how each one fits the task.",
        [PromptArgument(name="task", description="What you want to do, e.g. 'transcribe sales calls'", required=True),
         PromptArgument(name="budget", description="Optional: free, freemium or paid", required=False)],
    ),
    "build_ai_workflow": (
        "Turn a goal into a step-by-step AI workflow with one tool per step, plus a shareable board link.",
        [PromptArgument(name="goal", description="What you want to achieve, e.g. 'launch a weekly podcast'", required=True),
         PromptArgument(name="profession", description="Optional: your role, e.g. 'marketer'", required=False)],
    ),
    "compare_tools": (
        "Compare specific AI tools side by side: pricing model, strengths, and which fits which use case.",
        [PromptArgument(name="tools", description="Two or three tool names, e.g. 'Claude, ChatGPT, Gemini'", required=True)],
    ),
}


def _prompt_text(name, a):
    if name == "find_ai_tool":
        budget = f" My budget: {a['budget']}." if a.get("budget") else ""
        return (f"I need an AI tool to: {a['task']}.{budget}\n\n"
                "Use the GateOnAI tools: call search_ai_tools to find candidates, then compare_ai_tools on the two or "
                "three strongest. Say which one fits my task and why in two or three sentences, as your own reading of the data (GateOnAI does not pick a winner), and give each tool's GateOnAI "
                "link. If GDPR or EU hosting comes up, report only what the providers themselves state.")
    if name == "build_ai_workflow":
        role = f" I work as: {a['profession']}." if a.get("profession") else ""
        return (f"Build a step-by-step AI workflow for this goal: {a['goal']}.{role}\n\n"
                "Use get_ai_workflow to plan the steps with one tool per step, then build_workflow_board to give me a "
                "shareable board link. Keep only the steps I actually need, and say what each step does.")
    return (f"Compare these AI tools for me: {a['tools']}.\n\n"
            "Use compare_ai_tools (and get_tool_details where you need more). Summarize the pricing model, main strengths and "
            "limits, then tell me which one fits which use case. For GDPR or EU hosting, report only what the "
            "providers themselves state.")


async def list_prompts(ctx, params):
    return ListPromptsResult(prompts=[Prompt(name=n, description=d, arguments=args) for n, (d, args) in PROMPTS.items()])


async def get_prompt(ctx, params):
    name, arguments = params.name, params.arguments
    if name not in PROMPTS:
        raise ValueError(f"Unknown prompt: {name}")
    a = {k: str(v).strip() for k, v in (arguments or {}).items() if v is not None and str(v).strip()}
    missing = [p.name for p in PROMPTS[name][1] if p.required and p.name not in a]
    if missing:
        raise ValueError(f"Missing required argument(s): {', '.join(missing)}")
    return GetPromptResult(description=PROMPTS[name][0], messages=[
        PromptMessage(role="user", content=TextContent(type="text", text=_prompt_text(name, a)))])


async def list_tools(ctx, params):
    """Every tool declares the same output contract (OUTPUT_SCHEMA), filled in call_tool()."""
    result = await _list_tools_raw()
    _p1d_extend_tools(result.tools)  # 2026-11-26 P1d
    if not any(t.name == 'shortlist_tools' for t in result.tools):
        result.tools.append(_shortlist_tool_def())  # 2026-12-18
    for t in result.tools:
        if t.annotations is not None and not t.annotations.title:
            t.annotations.title = t.title  # 2026-12-29: the Claude directory reads the title here too
        t.output_schema = OUTPUT_SCHEMA
    return result


_WF_SLUGS = {"at": 0.0, "slugs": []}


async def _resolve_workflow_template(prof):
    """Free-text profession -> real template slug (2,800+ exist, e.g. 'marketer' -> 'digital-marketer').
    Returns (data, slug), or (None, helpful message) when nothing matches. 2026-09-28."""
    import time
    prof = re.sub(r"[^a-z0-9]+", "-", str(prof or "").lower()).strip("-")
    if prof:
        try:
            return await _get(f"/workflows/dynamic/{prof}/"), prof
        except httpx.HTTPStatusError as e:
            if e.response.status_code != 404:
                raise
    if time.time() - _WF_SLUGS["at"] > 3600 or not _WF_SLUGS["slugs"]:
        d = await _get("/workflows/dynamic/", {"page_size": 5000})
        items = d.get("results") or d.get("workflows") or []
        _WF_SLUGS.update(at=time.time(), slugs=[i.get("slug") for i in items if i.get("slug")])
    words = [w for w in prof.split("-") if w]
    cands = [sl for sl in _WF_SLUGS["slugs"] if words and all(w in sl for w in words)]
    if not cands and words:
        cands = [sl for sl in _WF_SLUGS["slugs"] if words[-1][:6] in sl]
    if cands:
        best = sorted(cands, key=len)[0]
        return await _get(f"/workflows/dynamic/{best}/"), best
    sample = ", ".join(_WF_SLUGS["slugs"][:15])
    return None, (f"No workflow template matches '{prof}'. Use get_ai_workflow for a custom workflow, "
                  f"or one of the {len(_WF_SLUGS['slugs']):,} template professions, e.g.: {sample}")


_EU = {"at": 0.0, "data": None}
EU_NOTE_FALLBACK = ("These are statements published by each provider on its own website, found by GateOnAI's automatic "
                    "check. GateOnAI does not audit, verify or certify compliance. Read the provider's current documents "
                    f"before relying on them. Disclaimer: {BASE_URL}/disclaimer")


async def _eu_rows():
    """2026-10-17: /api/eu-tools/ (provider sentence + source page + check date), read at most once an hour."""
    import time
    if _EU["data"] is None or time.time() - _EU["at"] > 3600:
        _EU.update(data=await _get("/eu-tools/"), at=time.time())
    return _EU["data"]


# ── P1d (2026-11-26, claude/mcp-a2a-plan-2026-11-25.md): one read-only tool per site service ──
# Every tool reads the same public /api/ endpoint the website page uses, so site and MCP always agree.
# Rules (same as the site): pricing model only, no "verified" / featured / affiliate fields, no visitor
# ratings, scores are GateOnAI's own method, IO connections are computed (not tested), pages that do not
# meet the publishing rule are marked as drafts. Slugs are checked before they go into a URL path.
# Heavy answers are kept in a small in-process cache (one fetch per key at a time, so many clients at once
# cause one API call, not many).
_P1D_SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,99}")
_P1D_CACHE = {}          # (path, params) -> (expires_at, data)
_P1D_LOCKS = {}
_P1D_TTL = {"/site-index/": 3600, "/io-graph/overview/": 3600, "/my-stack/roles/": 3600, "/tasks/explorer/": 1800,
            "/best-tools/": 1800, "/best-for/": 1800, "/categories/": 1800, "/ai-stack/": 1800}
_P1D_PAGES = {  # public page for each service (same paths the site uses)
    "category": "/categories/{}", "free": "/free-ai-tools/{}", "use_case": "/ai-tool-for/{}", "alternatives": "/alternatives/{}",
    "ai_stack": "/ai-stack-for/{}", "blog": "/blog/{}", "prompts": "/prompts/{}/", "my_stack": "/my-ai-stack",
    "community": "/workbench/community", "graph": "/graph", "browse": "/browse",
}
P1D_NEW_TOOLS = frozenset({"browse_categories", "find_tools_for_task", "get_alternatives", "get_ai_stack_page",
                           "get_stack_for_role", "get_best_for", "read_guides", "get_community_workflows"})


def _p1d_page(kind, slug=""):
    return BASE_URL + _P1D_PAGES[kind].format(slug)


def _p1d_slug(value):
    s = re.sub(r"[^a-z0-9-]+", "-", str(value or "").lower().strip()).strip("-")
    return s if _P1D_SLUG.fullmatch(s or "") else ""


async def _p1d_get(path, params=None, ttl=None):
    import time
    ttl = _P1D_TTL.get(path, 300) if ttl is None else ttl
    key = (path, tuple(sorted((params or {}).items())))
    hit = _P1D_CACHE.get(key)
    if hit and hit[0] > time.time():
        return hit[1]
    lock = _P1D_LOCKS.setdefault(key, asyncio.Lock())
    async with lock:
        hit = _P1D_CACHE.get(key)
        if hit and hit[0] > time.time():
            return hit[1]
        data = await _get(path, params)
        if len(_P1D_CACHE) > 400:  # bounded: drop the entries that expire first
            for k in sorted(_P1D_CACHE, key=lambda k: _P1D_CACHE[k][0])[:100]:
                _P1D_CACHE.pop(k, None); _P1D_LOCKS.pop(k, None)
        _P1D_CACHE[key] = (time.time() + ttl, data)
        return data


def _p1d_text(text, error=False):
    return CallToolResult(content=[TextContent(type="text", text=text)], isError=error)


def _p1d_words(q):
    return [w for w in re.split(r"[^a-z0-9]+", str(q or "").lower()) if len(w) > 1]


def _p1d_match(q, *fields):
    """Share of the query words found in the given fields (0..1); long words match on their first 6 letters
    ('transcribe' finds 'transcription', 'meetings' finds 'meeting')."""
    words = _p1d_words(q)
    hay = " ".join(str(f or "").lower() for f in fields)
    return sum(1 for w in words if (w[:6] if len(w) > 6 else w) in hay) / len(words) if words else 0.0


def _p1d_limit(arguments, default=10, top=30):
    try:
        return max(1, min(int(arguments.get("limit", default)), top))
    except (TypeError, ValueError):
        return default


def _p1d_tools_block(tools, limit):
    if isinstance(tools, dict):  # {step or group: [tools]} -> one flat list
        tools = [t for v in tools.values() for t in (v if isinstance(v, list) else [v])]
    out = []
    for t in (tools or [])[:limit]:
        if isinstance(t, dict) and isinstance(t.get("tool"), dict):
            t = t["tool"]
        if isinstance(t, dict) and t.get("slug"):
            out += [_fmt(t), ""]
        elif isinstance(t, str) and _P1D_SLUG.fullmatch(t):
            out += [f"- {t} → {BASE_URL}/tools/{t}", ""]
    return out


def _p1d_is_404(e):
    return isinstance(e, httpx.HTTPStatusError) and e.response.status_code == 404


def _p1d_step_lines(steps, limit=12):
    """Steps of an AI stack / role plan: label + the tool(s) of the step, whatever the exact keys are."""
    out = []
    for i, s in enumerate((steps or [])[:limit], 1):
        if not isinstance(s, dict):
            out.append(f"**Step {i}: {s}**"); continue
        label = s.get("action_label") or s.get("title") or s.get("label") or s.get("name") or s.get("step") or ""
        out.append(f"**Step {s.get('step_number', i)}: {label}**".rstrip())
        if s.get("purpose") or s.get("description"):
            out.append(f"  {(s.get('purpose') or s.get('description'))[:240]}")
        tools = s.get("tools") or ([s["tool"]] if isinstance(s.get("tool"), dict) else [])
        for t in tools[:3]:
            if isinstance(t, dict) and t.get("slug"):
                out.append(f"  Tool: {t.get('name', t['slug'])} ({t.get('pricing_type', '?')}) → {BASE_URL}/tools/{t['slug']}")
        out.append("")
    return out


async def _p1d_browse_categories(a):
    limit = _p1d_limit(a, 15, 40)
    cat = _p1d_slug(a.get("category"))
    if not cat:
        cats = sorted(await _p1d_get("/categories/"), key=lambda c: -(c.get("tools_count") or 0))
        lines = [f"## GateOnAI categories ({len(cats)})", ""]
        lines += [f"- **{c.get('name')}** - {c.get('tools_count', 0):,} tools → {_p1d_page('category', c.get('slug'))}" for c in cats]
        lines += ["", "Call browse_categories with category=<slug> for the tools of one category (free_only=true for the free list)."]
        return _p1d_text("\n".join(lines))
    try:
        info = await _p1d_get(f"/categories/{cat}/")
    except Exception as e:
        if _p1d_is_404(e):
            return _p1d_text(f"No category '{cat}'. Call browse_categories without arguments for the list of category slugs.", True)
        raise
    if a.get("free_only"):
        d = await _p1d_get(f"/free-tools/{cat}/")
        tools, page = d.get("tools", []), _p1d_page("free", cat)
        head = f"## Free-plan AI tools in {info.get('name', cat)} ({len(tools)})"
    else:
        tools = await _p1d_get(f"/categories/{cat}/tools/")
        tools = sorted(tools, key=lambda t: -(t.get("gateonai_score") or 0))
        page = _p1d_page("category", cat)
        head = f"## {info.get('name', cat)} - {len(tools)} AI tools (by GateOnAI Score)"
    lines = [head]
    if info.get("description"):
        lines.append(str(info["description"])[:300])
    lines += [""] + _p1d_tools_block(tools, limit) + [f"🔗 {page}"]
    return _p1d_text("\n".join(lines))


async def _p1d_find_tools_for_task(a):
    limit = _p1d_limit(a, 10, 30)
    task = str(a.get("task") or "").strip()
    if not task:
        pop = await _p1d_get("/tasks/popular/")
        lines = ["## Popular use cases on GateOnAI", ""]
        lines += [f"- **{t.get('name')}** - {t.get('tool_count', 0)} tools → {_p1d_page('use_case', t.get('slug'))}" for t in pop]
        lines += ["", "Call find_tools_for_task with task=<words or slug> for the tools of one use case."]
        return _p1d_text("\n".join(lines))
    slug = _p1d_slug(task)
    d = None
    if slug:
        try:
            d = await _p1d_get(f"/tasks/{slug}/")
        except Exception as e:
            if not _p1d_is_404(e):
                raise
    if d is None:
        ex = await _p1d_get("/tasks/explorer/")
        cards = [(c, _p1d_match(task, c.get("name"), c.get("slug"), c.get("area_name"))) for c in ex.get("cards", [])]
        cards = sorted([x for x in cards if x[1] >= 0.5], key=lambda x: (-x[1], -(x[0].get("n") or 0)))[:12]
        if not cards:
            return _p1d_text(f"No use case matches '{task}'. Try search_ai_tools with the same words, or call find_tools_for_task without arguments for popular use cases.")
        if len(cards) > 1 and cards[0][1] == cards[1][1]:
            lines = [f"## Use cases matching '{task}'", ""]
            lines += [f"- **{c.get('name')}** ({c.get('area_name', '')}) - {c.get('n', 0)} tools, slug `{c.get('slug')}` → {_p1d_page('use_case', c.get('slug'))}" for c, _ in cards]
            lines += ["", "Call find_tools_for_task again with one of these slugs."]
            return _p1d_text("\n".join(lines))
        card = cards[0][0]; slug = card.get("slug")
        try:
            d = await _p1d_get(f"/tasks/{slug}/")
        except Exception as e:
            if not _p1d_is_404(e):
                raise
            top = [t.get("name") or t.get("slug") if isinstance(t, dict) else str(t) for t in (card.get("top") or [])][:8]
            return _p1d_text("\n".join([f"## {card.get('name', slug)} ({card.get('area_name', '')})",
                                         f"{card.get('n', 0)} listed tools; top: {', '.join(filter(None, top)) or '-'}",
                                         f"🔗 {_p1d_page('use_case', slug)}"]))
    tools = d.get("tools", [])
    lines = [f"## AI tools for {d.get('name', slug)} ({len(tools)})"]
    if d.get("seo_description"):
        lines.append(str(d["seo_description"])[:300])
    lines += [""] + _p1d_tools_block(tools, limit)
    if d.get("indexable") is False:
        lines.append("_This use-case page does not meet GateOnAI's publishing rule yet (not indexed): treat it as a draft._\n")
    lines.append(f"🔗 {_p1d_page('use_case', d.get('slug', slug))}")
    return _p1d_text("\n".join(lines))


async def _p1d_get_alternatives(a):
    slug = _p1d_slug(a.get("slug"))
    if not slug:
        return _p1d_text("Give the tool slug, e.g. slug='chatgpt' (slugs appear in search_ai_tools results).", True)
    try:
        d = await _p1d_get(f"/alternatives/{slug}/")
    except Exception as e:
        if _p1d_is_404(e):
            return _p1d_text(f"No tool '{slug}' on GateOnAI. Find the slug with search_ai_tools first.", True)
        raise
    o, alts, meta = d.get("original", {}), d.get("alternatives", []), d.get("meta", {})
    lines = [f"## Alternatives to {o.get('name', slug)} ({meta.get('total', len(alts))} listed, {meta.get('free_count', 0)} with a free plan)",
             "Listed tools with a similar purpose, in GateOnAI's order. GateOnAI does not pick a winner.", ""]
    for t in alts[:_p1d_limit(a, 10, 20)]:
        lines.append(_fmt(t))
        if t.get("best_for"):
            lines.append(f"  Best for: {str(t['best_for'])[:160]}")
        lines.append("")
    lines.append(f"🔗 {_p1d_page('alternatives', slug)}")
    return _p1d_text("\n".join(lines))


async def _p1d_get_ai_stack_page(a):
    slug = _p1d_slug(a.get("audience"))
    if not slug:
        d = await _p1d_get("/ai-stack/")
        lines = ["## AI stack pages on GateOnAI (one plan per audience)", ""]
        for p in d.get("pages", []):
            note = "" if p.get("indexable", True) else " _(draft)_"
            st = p.get("steps")
            st = f"{len(st)} steps ({', '.join(str(x) for x in st[:6])})" if isinstance(st, list) else f"{st or 0} steps"
            lines.append(f"- **{p.get('title')}** - {st}, {p.get('tool_count', 0)} tools, slug `{p.get('slug')}`{note} → {_p1d_page('ai_stack', p.get('slug'))}")
        lines += ["", "Call get_ai_stack_page with audience=<slug> for the steps and tools of one page."]
        return _p1d_text("\n".join(lines))
    try:
        d = await _p1d_get(f"/ai-stack/{slug}/")
    except Exception as e:
        if _p1d_is_404(e):
            return _p1d_text(f"No AI stack page '{slug}'. Call get_ai_stack_page without arguments for the list.", True)
        raise
    wf = d.get("workflow")
    steps = d.get("steps") if isinstance(d.get("steps"), list) else (
        wf.get("steps", []) if isinstance(wf, dict) else wf if isinstance(wf, list) else [])
    lines = [f"## {d.get('title', slug)}"]
    for k in ("intro", "description"):
        if d.get(k):
            lines.append(str(d[k])[:400]); break
    lines += [""] + _p1d_step_lines(steps)
    if d.get("left_out_steps"):
        lines.append(f"Steps left out (no listed tool meets the rule yet): {len(d['left_out_steps'])}")
    if d.get("notice"):
        lines.append(f"_{str(d['notice'])[:300]}_")
    if d.get("indexable") is False:
        lines.append("_This page does not meet GateOnAI's publishing rule yet (not indexed): treat it as a draft._")
    lines.append(f"\n🔗 {_p1d_page('ai_stack', slug)}")
    return _p1d_text("\n".join(lines))


async def _p1d_role_tool(t):
    """The API gives slugs for a role: read the name, pricing and score; the slug alone if that fails."""
    if not (isinstance(t, str) and _P1D_SLUG.fullmatch(t)):
        return t
    try:
        return await _p1d_get(f"/tools/{t}/", ttl=3600)
    except Exception:
        return t


async def _p1d_get_stack_for_role(a):
    role = str(a.get("role") or "").strip()
    if not role:
        return _p1d_text("Give a role or profession, e.g. role='podcast producer' or role='nurse'.", True)
    d = await _p1d_get("/my-stack/roles/")
    roles = [r for r in d.get("roles", []) if isinstance(r, list) and r]
    slug = _p1d_slug(role)
    exact = [r for r in roles if r[0] == slug]
    if not exact:
        scored = sorted(((r, _p1d_match(role, *r)) for r in roles), key=lambda x: -x[1])
        scored = [x for x in scored if x[1] >= 0.5][:10]
        if not scored:
            return _p1d_text(f"No role matches '{role}' among {len(roles):,} roles. Try a shorter job title.")
        if len(scored) > 1 and scored[0][1] == scored[1][1]:
            lines = [f"## Roles matching '{role}'", ""]
            lines += [f"- {' · '.join(str(x) for x in r[1:])} - slug `{r[0]}`" for r, _ in scored]
            lines += ["", "Call get_stack_for_role again with one of these slugs."]
            return _p1d_text("\n".join(lines))
        exact = [scored[0][0]]
    r = await _p1d_get(f"/my-stack/role/{exact[0][0]}/")
    lines = [f"## AI stack for {r.get('profession', exact[0][0])}" + (f" ({r['sector']})" if r.get("sector") else ""), ""]
    tools = [await _p1d_role_tool(t) for t in r["tools"]] if isinstance(r.get("tools"), list) else r.get("tools")
    steps = r.get("steps") or []
    if steps and isinstance(tools, list) and len(steps) == len(tools) and all(isinstance(s, str) for s in steps):
        for i, (s, t) in enumerate(zip(steps, tools), 1):  # the page shows one tool for each step, in this order
            lines += [f"**Step {i}: {s}**", _fmt(t) if isinstance(t, dict) else f"  → {BASE_URL}/tools/{t}", ""]
        tools = None
    elif steps:
        lines += _p1d_step_lines(steps)
    tl = _p1d_tools_block(tools, _p1d_limit(a, 10, 20))
    if tl:
        lines += ["", "### Tools"] + tl
    lines.append(f"🔗 {_p1d_page('my_stack')}")
    return _p1d_text("\n".join(lines))


async def _p1d_get_best_for(a):
    goal, cat = str(a.get("goal") or "").strip(), _p1d_slug(a.get("category"))
    if cat:
        d = await _p1d_get("/best-tools/")
        c = next((c for c in d.get("categories", []) if c.get("category_slug") == cat), None)
        if not c:
            return _p1d_text(f"No category '{cat}'. Call browse_categories for the category slugs.", True)
        lines = [f"## GateOnAI's list for {c.get('category_name', cat)} ({d.get('year', '')})", ""]
        lines += _p1d_tools_block(c.get("tools", []), _p1d_limit(a, 10, 20))
        lines.append(f"🔗 {_p1d_page('category', cat)}")
        return _p1d_text("\n".join(lines))
    goals = await _p1d_get("/best-for/")
    if goal:
        g = max(goals, key=lambda g: _p1d_match(goal, g.get("key"), g.get("label"), g.get("desc")), default=None)
        if g and _p1d_match(goal, g.get("key"), g.get("label"), g.get("desc")) > 0:
            lines = [f"## {g.get('label')}", str(g.get("desc") or ""), f"{g.get('total', 0)} tools, {g.get('free_count', 0)} with a free plan. Top 3 by GateOnAI Score:", ""]
            lines += _p1d_tools_block(g.get("tools", []), 3)
            for k in ("browse_url", "alts_url"):
                if str(g.get(k) or "").startswith("/"):
                    lines.append(f"🔗 {BASE_URL}{g[k]}")
            return _p1d_text("\n".join(lines))
    lines = ["## Goals on GateOnAI (top tools by GateOnAI Score)", ""]
    for g in goals:
        names = ", ".join(t.get("name", "") for t in g.get("tools", [])[:3])
        lines.append(f"- **{g.get('label')}** (`{g.get('key')}`) - {g.get('total', 0)} tools; top: {names}")
    lines += ["", "Call get_best_for with goal=<key or words>, or category=<slug> for one category's list."]
    return _p1d_text("\n".join(lines))


def _p1d_plain(html, n):
    t = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", str(html or ""))
    t = re.sub(r"\s+", " ", re.sub(r"(?s)<[^>]+>", " ", t)).strip()
    return t[:n] + ("..." if len(t) > n else "")


async def _p1d_read_guides(a):
    slug = _p1d_slug(a.get("slug"))
    if slug:
        try:
            p = await _p1d_get(f"/blog/{slug}/")
        except Exception as e:
            if _p1d_is_404(e):
                return _p1d_text(f"No guide '{slug}'. Call read_guides without slug for the list.", True)
            raise
        content = str(p.get("content") or "")
        heads = re.findall(r"(?is)<h[23][^>]*>(.*?)</h[23]>", content) or re.findall(r"(?m)^#{2,3}\s+(.+)$", content)
        lines = [f"## {p.get('title', slug)}", f"Published {str(p.get('published_at') or '')[:10]} · {p.get('read_time', '?')} min read", ""]
        if p.get("excerpt"):
            lines += [str(p["excerpt"])[:400], ""]
        if heads:
            lines += ["### Sections"] + [f"- {_p1d_plain(h, 120)}" for h in heads[:20]] + [""]
        lines += ["### Start of the text", _p1d_plain(content, 1500), ""]
        try:
            rel = await _p1d_get(f"/blog/{slug}/related-tools/")
            if rel.get("tools"):
                lines += ["### Tools named in this guide"] + _p1d_tools_block(rel["tools"], 8)
        except Exception:
            pass
        lines.append(f"🔗 Full text: {_p1d_page('blog', slug)}")
        return _p1d_text("\n".join(lines))
    query, posts, page = str(a.get("query") or "").strip(), [], 1
    while page <= 3:
        d = await _p1d_get("/blog/", {"page": page} if page > 1 else None)
        posts += d.get("results", [])
        if not d.get("next"):
            break
        page += 1
    if query:
        posts = sorted([p for p in posts if _p1d_match(query, p.get("title"), p.get("excerpt"), " ".join(p.get("tag_list") or [])) >= 0.5],
                       key=lambda p: -_p1d_match(query, p.get("title"), p.get("excerpt")))
    lines = [f"## GateOnAI guides" + (f" matching '{query}'" if query else " (newest first)"), ""]
    for p in posts[:_p1d_limit(a, 10, 30)]:
        lines += [f"**{p.get('title')}** ({str(p.get('published_at') or '')[:10]}, {p.get('read_time', '?')} min)",
                  f"  {str(p.get('excerpt') or '')[:200]}", f"  slug `{p.get('slug')}` → {_p1d_page('blog', p.get('slug'))}", ""]
    if len(lines) == 2:
        lines.append("No guide matches. Try fewer words.")
    return _p1d_text("\n".join(lines))


async def _p1d_get_community_workflows(a):
    d = await _p1d_get("/workbench/community/")
    rows, q = d.get("results", []), str(a.get("query") or "").strip()
    if q:
        rows = [w for w in rows if _p1d_match(q, w.get("title"), w.get("description"), w.get("profession")) >= 0.5]
    lines = ["## Workflows shared on GateOnAI" + (f" matching '{q}'" if q else ""),
             "Boards that GateOnAI (official) or visitors chose to share. No personal data is shown.", ""]
    for w in rows[:_p1d_limit(a, 10, 30)]:
        tools = [t.get("name") or t.get("slug") if isinstance(t, dict) else str(t) for t in (w.get("tools") or [])][:8]
        lines += [f"**{w.get('title')}**" + (" (GateOnAI)" if w.get("official") else "") + (f" - {w['profession']}" if w.get("profession") else ""),
                  *([f"  {str(w['description'])[:200]}"] if w.get("description") else []),
                  f"  {len(w['steps']) if isinstance(w.get('steps'), list) else w.get('steps', '?')} steps · tools: {', '.join(filter(None, tools)) or '-'} · copied {w.get('fork_count', 0)} times", ""]
    if not rows:
        lines.append("No shared workflow matches.")
    lines.append(f"🔗 {_p1d_page('community')}")
    return _p1d_text("\n".join(lines))


async def _p1d_tool_extras(slug, include):
    """get_tool_details include=[...]: extra sections from the tool's other site services."""
    out = []
    if "use_cases" in include:
        d = await _p1d_get(f"/tools/{slug}/use-cases/")
        ucs = [u for u in d.get("use_cases", []) if isinstance(u, dict)]
        out += ["\n### Use cases on GateOnAI"] + ([f"- {u.get('name') or u.get('title')} → {_p1d_page('use_case', u.get('slug'))}" for u in ucs[:12] if u.get("slug")] or ["- none listed yet"])
    if "guides" in include:
        d = await _p1d_get(f"/tools/{slug}/related-posts/")
        out += ["\n### GateOnAI guides that mention it"] + ([f"- {p.get('title')} ({str(p.get('published_at') or '')[:10]}) → {_p1d_page('blog', p.get('slug'))}" for p in d.get("posts", [])[:6]] or ["- none yet"])
    if "prompts" in include:
        d = await _p1d_get(f"/prompts/for-tool/{slug}/")
        out += ["\n### Prompts for it, by profession"] + ([f"- {p.get('profession_name')}: {p.get('count', 0)} prompts → {_p1d_page('prompts', p.get('profession_slug'))}" for p in d.get("professions", [])[:10]] or ["- none yet"])
    if "dna" in include:
        d = await _p1d_get(f"/tools/{slug}/dna/")
        fmt = lambda v: ", ".join(str(x.get("name") or x.get("type") or x) if isinstance(x, dict) else str(x) for x in v) if isinstance(v, list) else str(v)
        out += ["\n### Tool DNA (GateOnAI tags)", f"- Takes in: {fmt(d.get('inputs', []))}", f"- Gives out: {fmt(d.get('outputs', []))}",
                f"- Computed connections: {fmt(d.get('connections'))}", f"- Data date: {d.get('data_date', '?')}",
                "Input/output tags are assigned automatically; connections are possible hand-overs, not tested integrations."]
    return out


async def _p1d_site_extras(a):
    out = []
    try:
        h = (await _p1d_get("/homepage/", ttl=900)).get("stats", {})
        for key, label in (("use_cases_live_count", "🎯 Use-case pages"), ("comparisons_count", "⚖️ Comparison pages"),
                           ("mcp_tools_count", "🔌 Tools with an MCP server listed")):
            if isinstance(h.get(key), int) and h[key] > 0:
                out.append(f"{label}: {h[key]:,}")
    except Exception:
        pass
    try:
        e = await _p1d_get("/eu-stats/", ttl=900)
        if e.get("checked_at"):
            out.append(f"🇪🇺 EU / GDPR provider statements last checked: {str(e['checked_at'])[:10]}")
    except Exception:
        pass
    if a.get("include_site_map"):
        d = await _p1d_get("/site-index/")
        out += ["", "### Site map (indexed pages by section)"]
        for s in d.get("sections", []):
            items = s.get("items", [])
            sample = ", ".join(BASE_URL + i["url"] for i in items[:3] if isinstance(i, dict) and str(i.get("url", "")).startswith("/"))
            out.append(f"- **{s.get('title')}**: {len(items)} pages, e.g. {sample}")
    return out


async def _p1d_graph_overview():
    d = await _p1d_get("/io-graph/overview/")
    names = {n.get("slug"): n for n in d.get("nodes", []) if isinstance(n, dict)}
    deg = {}
    for e in d.get("edges", []):
        for k in ("source", "target"):
            deg[e.get(k)] = deg.get(e.get(k), 0) + 1
    lines = ["## GateOnAI IO-Compatibility Graph - overview",
             f"{d.get('total_tools', '?')} tools, {d.get('total_edges', '?')} computed connections (from automatically assigned input/output tags; not tested).",
             "", "### Most connected tools in the overview"]
    for slug, n in sorted(deg.items(), key=lambda x: -x[1])[:12]:
        if slug in names:
            lines.append(f"- **{names[slug].get('name', slug)}** - connections shown: {n} → {BASE_URL}/tools/{slug}")
    lines += ["", "Call get_compatible_tools with slug=<tool> for one tool's connections.", f"🔗 {_p1d_page('graph')}"]
    return _p1d_text("\n".join(lines))


_P1D_IMPL = {"browse_categories": _p1d_browse_categories, "find_tools_for_task": _p1d_find_tools_for_task,
             "get_alternatives": _p1d_get_alternatives, "get_ai_stack_page": _p1d_get_ai_stack_page,
             "get_stack_for_role": _p1d_get_stack_for_role, "get_best_for": _p1d_get_best_for,
             "read_guides": _p1d_read_guides, "get_community_workflows": _p1d_get_community_workflows}


def _p1d_handles(name, arguments):
    return name in _P1D_IMPL or (name == "get_compatible_tools" and not str(arguments.get("slug") or "").strip())


async def _p1d_call(name, arguments):
    try:
        if name == "get_compatible_tools":
            return await _p1d_graph_overview()
        return await _P1D_IMPL[name](arguments)
    except Exception as e:
        logger.error(f"{name} failed: {e}")
        return _p1d_text(f"Error: {_why_failed(e)}", True)


async def _p1d_after(name, arguments, result):
    """Optional extra sections for get_tool_details (include) and get_site_stats; the default answer is unchanged."""
    if getattr(result, "is_error", False):
        return result
    try:
        extra = []
        if name == "get_tool_details" and arguments.get("include"):
            inc = {str(x) for x in arguments["include"]} if isinstance(arguments["include"], list) else {str(arguments["include"])}
            slug = _p1d_slug(arguments.get("slug"))
            if slug:
                extra = await _p1d_tool_extras(slug, inc)
        elif name == "get_site_stats":
            extra = await _p1d_site_extras(arguments)
        if extra:
            for block in result.content:
                if getattr(block, "type", None) == "text":
                    block.text = block.text + "\n" + "\n".join(extra)
                    break
    except Exception as e:
        logger.error(f"{name} extra sections failed: {e}")
    return result


_P1D_RO = {"readOnlyHint": True, "openWorldHint": True, "destructiveHint": False, "idempotentHint": True}
_P1D_LIMIT = {"type": "integer", "default": 10, "description": "How many tools / items to return (default 10)"}


def _p1d_tool_defs():
    T = lambda name, title, desc, props, req=(): Tool(name=name, title=title, annotations=_P1D_RO, description=desc,
                                                       inputSchema={"type": "object", "properties": props, **({"required": list(req)} if req else {})})
    return [
        T("browse_categories", "Browse AI Tool Categories",
          "All GateOnAI categories with their tool counts, or the tools of one category ordered by GateOnAI Score (free_only=true: the category's free-plan list). Same data as the site's category pages. Pricing model only, never prices.",
          {"category": {"type": "string", "description": "Category slug, e.g. 'ai-agents'. Leave out for the list of categories."},
           "free_only": {"type": "boolean", "default": False, "description": "Only tools with a free plan (the site's free-tools list)"},
           "limit": _P1D_LIMIT}),
        T("find_tools_for_task", "Find AI Tools for a Use Case",
          "GateOnAI's use-case pages (/ai-tool-for/...): the tools listed for one task such as 'blog writing' or '3d image generation'. Give words or a slug; without a task you get the popular use cases. Pages that do not meet GateOnAI's publishing rule are marked as drafts.",
          {"task": {"type": "string", "description": "Task words or use-case slug, e.g. 'transcribe meetings' or 'blog-writing'"}, "limit": _P1D_LIMIT}),
        T("get_alternatives", "Get Alternatives to an AI Tool",
          "Listed AI tools with a similar purpose to one tool (the site's /alternatives/ page): pricing model, category, GateOnAI Score. GateOnAI does not pick a winner.",
          {"slug": {"type": "string", "description": "Tool slug, e.g. 'chatgpt', 'notion', 'midjourney'"}, "limit": _P1D_LIMIT}, ["slug"]),
        T("get_ai_stack_page", "Get an AI Stack Page",
          "GateOnAI's AI stack pages (/ai-stack-for/...): a step-by-step plan of listed tools for one audience, such as content creators or designers. Without audience you get the list of pages.",
          {"audience": {"type": "string", "description": "Page slug, e.g. 'content-creators'. Leave out for the list."}}),
        T("get_stack_for_role", "Get an AI Stack for a Role",
          "My AI Stack: the listed tools and steps that GateOnAI's My AI Stack page shows for one job role (thousands of roles across sectors). Give a job title; if several roles match, you get their slugs to choose from.",
          {"role": {"type": "string", "description": "Job title or role slug, e.g. 'podcast producer', 'nurse', 'data-analyst'"}, "limit": _P1D_LIMIT}, ["role"]),
        T("get_best_for", "Get Top Tools for a Goal or Category",
          "Top listed tools by GateOnAI Score for one goal (e.g. writing, images, coding) or for one category. Without arguments you get the goals. Scores are GateOnAI's own method, not an industry standard.",
          {"goal": {"type": "string", "description": "Goal key or words, e.g. 'writing', 'video'"},
           "category": {"type": "string", "description": "Category slug instead of a goal, e.g. 'ai-agents'"},
           "limit": {"type": "integer", "default": 10, "description": "How many tools for a category (default 10). A goal always gives its top 3."}}),
        T("read_guides", "Read GateOnAI Guides",
          "GateOnAI's guides and weekly notes (the blog): list or search them, or read one by slug - sections, the start of the text, the tools it names and the link to the full text.",
          {"query": {"type": "string", "description": "Words to search titles, summaries and tags"},
           "slug": {"type": "string", "description": "Guide slug to read one guide"}, "limit": _P1D_LIMIT}),
        T("get_community_workflows", "Get Shared AI Workflows",
          "Workflow boards shared on GateOnAI (by GateOnAI or by visitors who chose to share them): title, steps, tools and how often they were copied. No personal data.",
          {"query": {"type": "string", "description": "Words to filter by title, description or profession"}, "limit": _P1D_LIMIT}),
    ]


def _p1d_extend_tools(tools):
    """Adds the P1d tools and the optional inputs of three existing tools (their default answers do not change)."""
    for t in tools:
        props = (t.input_schema or {}).setdefault("properties", {})
        if t.name == "get_tool_details":
            props["include"] = {"type": "array", "items": {"type": "string", "enum": ["use_cases", "guides", "prompts", "dna"]},
                                "description": "Optional extra sections: use_cases (use-case pages listing it), guides (GateOnAI guides that mention it), prompts (prompt counts by profession), dna (input/output tags and connections)"}
        elif t.name == "get_site_stats":
            props["include_site_map"] = {"type": "boolean", "default": False, "description": "Also list the site's sections with page counts and example links"}
        elif t.name == "get_compatible_tools":
            t.input_schema.pop("required", None)
            t.description += " Without a slug: an overview of the whole graph and its most connected tools."
    tools.extend(_p1d_tool_defs())
    return tools


async def _call_tool_impl(name, arguments):
    try:
        if name == "search_ai_tools":
            query = arguments.get("query", "")
            limit = min(arguments.get("limit", 10), 24)
            has_filters = any(arguments.get(k) for k in ("category", "pricing", "gdpr_only", "eu_hosted_only"))
            # Fixed 2026-08-22: this used plain keyword ?search= matching,
            # which noticeably under-performs GateOnAI's own MiniLM-based
            # semantic search (e.g. "remove background noise from podcast"
            # keyword-matched on "remove"/"background" independently and
            # surfaced a generic noise-generator tool ahead of the actual
            # best match, Cleanvoice AI, a purpose-built podcast editor).
            # The semantic endpoint only accepts a free-text query, no
            # filters - so use it for genuine natural-language queries
            # (the common case), and fall back to the filterable keyword
            # endpoint whenever category/pricing/gdpr/eu_hosted filters
            # are actually requested, since semantic search can't apply
            # them at all.
            if has_filters:
                p = {"search": query, "page_size": limit, "ordering": "-gateonai_score"}
                if arguments.get("category"): p["category__slug"] = arguments["category"]
                if arguments.get("pricing"):  p["pricing_type"] = arguments["pricing"]
                if arguments.get("gdpr_only"): p["gdpr_compliant"] = "true"
                if arguments.get("eu_hosted_only"): p["eu_hosted"] = "true"
                d = await _get("/tools/", p)
                r = d.get("results", [])
                count = d.get("count", len(r))
                mode_note = ""
            else:
                d = await _post("/semantic-search/", {"query": query, "explain": False})
                r = (d.get("results") or [])[:limit]
                count = len(r)
                mode_note = " (semantic match)"
            if not r:
                return CallToolResult(content=[TextContent(type="text",text=f"No tools found for '{query}'.")])
            lines = [f"## Search: '{query}' — {count} results{mode_note}\n"]
            for t in r: lines.append(_fmt(t)); lines.append("")
            return CallToolResult(content=[TextContent(type="text",text="\n".join(lines))])
        elif name == "get_ai_workflow":
            d = await _plan_workflow(str(arguments.get("query") or "").strip()[:400])
            if d is None:
                return CallToolResult(content=[TextContent(type="text", text=_PLAN_BUSY)], isError=True)
            if d.get("needs_clarification"):
                return CallToolResult(content=[TextContent(type="text", text=_plan_question(d, name))])
            tools=d.get("tools",[]); wflows=d.get("workflows",[]); prof=d.get("meta",{}).get("profession","your role")
            lines=[f"# AI Workflow: {(arguments.get('query') or prof)[:80]}\n"]
            src = wflows or tools
            for i,s in enumerate(src,1):
                n=s.get("step") or " - ".join(x for x in (s.get("action_label"), s.get("name")) if x) or f"Step {i}"
                desc=_cut(s.get("description") or s.get("why_text") or s.get("tagline") or "", 320)
                lines.append(f"**Step {i}: {n}**")
                if desc: lines.append(f"  {desc}")
                if s.get("loose_match"): lines.append("  Loose match: check the tool's page before relying on it.")
                url=s.get("tool_url",""); slug=s.get("slug","")
                if url: lines.append(f"  → {url}")
                elif slug: lines.append(f"  → {BASE_URL}/tools/{slug}")
                lines.append("")
            lines += _missing_lines(d)
            if not src and not d.get("missing_steps"): lines.append("No suitable tools were found in the GateOnAI catalogue for this goal. Try to name the steps, e.g. 'transcribe a meeting and write a summary'.\n")
            lines.append(f"🔗 {BASE_URL}/build-my-business-ai-workflow")
            return CallToolResult(content=[TextContent(type="text",text="\n".join(lines))])
        elif name == "build_workflow_board":
            goal = str(arguments.get("goal", "")).strip()[:400]
            if len(goal) < 8:
                return CallToolResult(content=[TextContent(type="text", text="Please describe the goal in a bit more detail (at least a short sentence).")])
            d = await _plan_workflow(goal)
            if d is None:
                return CallToolResult(content=[TextContent(type="text", text=_PLAN_BUSY)], isError=True)
            if d.get("needs_clarification"):
                return CallToolResult(content=[TextContent(type="text", text=_plan_question(d, name))])
            steps = [s for s in (d.get("tools") or []) if s.get("slug")][:6]
            if not steps:
                return CallToolResult(content=[TextContent(type="text", text="\n".join([f"No suitable tools were found in the GateOnAI catalog for: {goal}", ""] + _missing_lines(d)))])
            is_wf = d.get("is_workflow") is True
            title = (goal[0].upper() + goal[1:])[:80]
            url = _board_share_link(title, steps, is_wf)  # nothing is saved on the server
            lines = [f"# Workflow board: {title}\n"]
            for i, s in enumerate(steps, 1):
                lines.append(f"**Step {i}: {s.get('action_label') or s.get('name')}** - {s.get('name')}")
                if s.get("why_text"): lines.append(f"  {s['why_text']}")
                if s.get("loose_match"): lines.append("  Loose match: check the tool's page before relying on it.")
                lines.append(f"  → {BASE_URL}/tools/{s['slug']}")
            lines += [""] + _missing_lines(d)
            lines.append(f"\n🔗 Open or clone this board (free, no account). The board is contained in the link itself; "
                         f"GateOnAI does not store it: {url}")
            lines.append(f"\n_Generated automatically from GateOnAI catalog data. Tool availability, features and pricing change often - check with each provider. Terms: {BASE_URL}/terms_")
            return CallToolResult(content=[TextContent(type="text", text="\n".join(lines))])
        elif name == "analyze_ai_stack":
            slugs = [str(s).strip().lower() for s in (arguments.get("tool_slugs") or []) if str(s).strip()][:40]
            if len(slugs) < 2:
                return CallToolResult(content=[TextContent(type="text", text="Provide at least 2 GateOnAI tool slugs.")])
            d = await _get("/tools/analyze-stack/", {"slugs": ",".join(slugs)})
            names = {t["slug"]: t["name"] for t in d.get("tools_found", [])}
            lines = ["# Stack observations (GateOnAI data)\n", "_Automated observations - not recommendations and not judgments about any provider._\n"]
            nf = d.get("tools_not_found") or []
            if nf: lines.append("**Not currently listed in the GateOnAI catalog:** " + ", ".join(nf))
            for o in d.get("category_overlaps") or []:
                lines.append(f"- {len(o['tools'])} tools in {o['category']}: " + ", ".join(t['name'] for t in o['tools']) + " (depending on use, you may not need all of them)")
            edges = sorted(d.get("stack_connections") or [], key=lambda e: e.get("weight", 0), reverse=True)[:8]
            if edges:
                lines.append("\n**Data connections in GateOnAI's compatibility graph:**")
                for e in edges:
                    lines.append(f"- {names.get(e['from'], e['from'])} → {names.get(e['to'], e['to'])} ({', '.join((e.get('shared_types') or [])[:3])})")
                lines.append("_A missing connection does not mean two tools cannot work together: the graph keeps only each tool's strongest links._")
            # 2026-10-31: My AI Stack DNA (same data as the page /my-ai-stack)
            try:
                s = await _get("/my-stack/", {"t": ",".join(slugs)})
            except Exception:
                s = None
            if s and s.get("tools"):
                io = (s.get("legend") or {}).get("io") or {}
                lab = lambda ks: ", ".join((io.get(k) or {}).get("label", k) for k in ks)  # noqa: E731
                sn = {t["slug"]: t["name"] for t in s["tools"]}
                lines.append(f"\n## My AI Stack DNA ({len(s['tools'])} tools)")
                if s.get("flows"):
                    lines.append("**What the stack can make together (by input/output type):**")
                    for f in s["flows"]:
                        lines.append(f"- {lab([f['from']])} → {lab(f['to'])}")
                for o in s.get("overlaps") or []:
                    lines.append(f"- Same inputs and outputs ({lab(o['inputs'])} → {lab(o['outputs'])}): " + ", ".join(sn.get(x, x) for x in o["tools"]))
                if s.get("suggestions"):
                    lines.append("**Output types none of these tools gives, with the highest-scored tools that take something the stack already has (no paid placement):**")
                    for g in s["suggestions"]:
                        lines.append(f"- {lab([g['gives']])}: " + ", ".join(f"{t['name']} (GateOnAI Score {t['score']}, {BASE_URL}/tools/{t['slug']})" for t in g["tools"]))
                fc = s.get("facts") or {}
                lines.append(f"**Facts:** EU hosting stated by the provider: {fc.get('eu_hosting_stated', 0)} of {fc.get('tools', 0)}; listed MCP server: {fc.get('mcp', 0)} of {fc.get('tools', 0)}; not tagged yet: {len(fc.get('untagged') or [])}" + (f"; data of {fc['data_date']}" if fc.get("data_date") else "") + ".")
                lines.append("_A connection means one tool gives out a type of content the other takes in (GateOnAI input/output tags) - not a confirmed integration between the products._")
                if len(slugs) > len(s["tools"]):
                    lines.append(f"_My AI Stack DNA used the first {len(s['tools'])} listed tools (its limit is {s.get('max_tools', len(s['tools']))})._")
                lines.append(f"🧬 See this stack animated and share it: {BASE_URL}{s['share']['page']}")
            lines.append(f"\n🔗 Explore and connect these tools visually: {BASE_URL}/workbench")
            lines.append(f"\n_Provided as is, for general information only, without any warranty; not professional or purchasing advice. Check with each provider. Terms: {BASE_URL}/terms_")
            return CallToolResult(content=[TextContent(type="text", text="\n".join(lines))])
        elif name == "compare_ai_tools":
            s1=arguments.get("tool1_slug","").lower().strip(); s2=arguments.get("tool2_slug","").lower().strip()
            s3 = str(arguments.get("tool3_slug") or "").lower().strip()
            if s3:  # 3-way comparison, same data as gateonai.com/compare/a/b/c
                d = await _get(f"/compare3/{s1}/{s2}/{s3}/")
                ts = [d.get(k, {}) for k in ("tool1", "tool2", "tool3")]
                lines = ["## " + " vs ".join(t.get("name", sl) for t, sl in zip(ts, (s1, s2, s3))) + "\n"]
                for i, t in enumerate(ts, 1):
                    lines.append(f"### Tool {i}\n{_fmt(t, True)}")
                lines.append(f"\n🔗 {BASE_URL}/compare/{s1}/{s2}/{s3}")
                return CallToolResult(content=[TextContent(type="text", text="\n".join(lines))])
            d=await _get(f"/compare/{s1}/{s2}/")
            t1=d.get("tool1",{}); t2=d.get("tool2",{})
            lines=[f"## {t1.get('name',s1)} vs {t2.get('name',s2)}\n### Tool 1\n{_fmt(t1,True)}\n### Tool 2\n{_fmt(t2,True)}"]
            sc1=t1.get("gateonai_score",0) or 0; sc2=t2.get("gateonai_score",0) or 0
            lines.append("\n_GateOnAI does not pick a winner. The GateOnAI Score follows GateOnAI's own automatic method, not a universal ranking._")  # 2026-11-25 P1a: no winner
            lines.append(f"\n🔗 {BASE_URL}/compare/{s1}/{s2}")
            return CallToolResult(content=[TextContent(type="text",text="\n".join(lines))])
        elif name == "get_tool_details":
            slug=arguments.get("slug","").lower().strip(); d=await _get(f"/tools/{slug}/")
            lines=[f"## {d.get('name',slug)}\n",_fmt(d,True)]
            desc=d.get("description","")
            if desc: lines.append(f"\n### Description\n{desc[:500]}{'...' if len(desc)>500 else ''}")
            if d.get("cons"):
                c=d["cons"] if isinstance(d["cons"],str) else " | ".join(d["cons"][:3])
                lines.append(f"\n**Cons:** {c}")
            pdocs=d.get("provider_docs")  # 2026-12-02 (#59): same box as the tool page
            if pdocs and pdocs.get("links"):
                lines.append(f"\n### {pdocs.get('title')}")
                lines.append(" · ".join(f"[{l.get('label')}]({l.get('url')})" for l in pdocs["links"]))
                lines.append(pdocs.get("intro", ""))
                for q in pdocs.get("questions") or []: lines.append(f"- {q}")
                lines.append(f"_{pdocs.get('note', '')}_")
            faq=d.get("faq",[])
            if faq:
                lines.append("\n### FAQ")
                for f in faq[:3]: lines.append(f"**Q: {f.get('question')}**\nA: {f.get('answer')}\n")
            lines.append(f"\n🔗 {BASE_URL}/tools/{slug}")
            return CallToolResult(content=[TextContent(type="text",text="\n".join(lines))])
        elif name == "get_trending_tools":
            d=await _get("/tools/trending/")
            tools=(d if isinstance(d,list) else d.get("results",[]))[:min(arguments.get("limit",10),20)]
            lines=["## 🔥 Trending AI Tools\n"]
            if not tools:  # 2026-10-29: an empty list is the honest answer, but say why
                lines.append("No tool is trending right now. Rule: at least 3 clicks to the tool's own website from "
                             "GateOnAI visitors in the last 7 days (bots not counted). No other ranking is shown in "
                             "its place.\n")
                lines.append("For recently added tools use whats_new; to find tools for a task use search_ai_tools.")
            for i,t in enumerate(tools,1): lines.append(f"{i}. {_fmt(t)}\n")
            if tools: lines.append("_Rule: at least 3 clicks to the tool's own website from GateOnAI visitors in the last 7 days (bots not counted), so the list can be short._")
            return CallToolResult(content=[TextContent(type="text",text="\n".join(lines))])
        elif name == "get_eu_gdpr_tools":
            # 2026-10-17: the provider's own sentence + source page + check date for every result (same data as
            # /eu-ai-tools); alphabetical, no score ranking; ends with the disclaimer note.
            key = "eu" if arguments.get("standard") == "eu_hosted" else "gdpr"
            try:
                limit = max(1, min(int(arguments.get("limit") or 10), 24))
            except (TypeError, ValueError):
                limit = 10
            cat = str(arguments.get("category") or "").strip().lower()
            q = str(arguments.get("query") or "").strip().lower()
            d = await _eu_rows()
            rows = [r for r in (d.get("results") or []) if r.get(key)]
            if cat:
                rows = [r for r in rows if (r.get("category_slug") or "").lower() == cat]
            if q:
                rows = [r for r in rows if q in f"{r.get('name', '')} {r.get('tagline', '')}".lower()]
            title = ("🇪🇺 AI tools whose providers state EU data hosting" if key == "eu"
                     else "🛡️ AI tools whose provider pages refer to the GDPR")
            shown = f" (showing {limit})" if len(rows) > limit else ""
            lines = [f"## {title} — {len(rows)} found{shown}\n"]
            for r in rows[:limit]:
                lines.append(f"**{r.get('name', '?')}** ({r.get('pricing') or '?'})")
                if r.get("category"): lines.append(f"  Category: {r['category']}")
                text, page = (r.get(f"{key}_text") or "").strip(), r.get(f"{key}_page") or ""
                if text: lines.append(f'  Provider statement: "{text[:300]}{"…" if len(text) > 300 else ""}"')
                if page: lines.append(f"  Source page: {page}")
                if page: _prov_add(page, "provider_statement", ("EU hosting statement: " if key == "eu" else "GDPR reference: ") + str(r.get("name", "")), r.get("checked_at"))  # 2026-12-18
                if r.get("checked_at"): lines.append(f"  Checked automatically on: {r['checked_at']}")
                if r.get("slug"): lines.append(f"  → {BASE_URL}/tools/{r['slug']}")
                lines.append("")
            if not rows:
                lines.append("No matching tools.")
            lines.append(f"Full list with sources and a CSV download: {BASE_URL}/eu-ai-tools")
            lines.append(f"\n_{d.get('note') or EU_NOTE_FALLBACK}_")
            return CallToolResult(content=[TextContent(type="text", text="\n".join(lines))])
        elif name == "get_prompts_for_profession":
            prof=arguments.get("profession","").lower().strip()
            n=_p1d_limit(arguments, 5, 20)
            d=await _get("/prompts/",{"profession":prof,"page_size":n})
            r=d.get("results",[])[:n]  # the API has pages of its own size
            if not r: return CallToolResult(content=[TextContent(type="text",text=f"No prompts for '{prof}'.")])
            lines=[f"## ✍️ Prompts for {prof.replace('-',' ').title()}\n"]
            for i,p in enumerate(r,1):
                lines.append(f"### {i}. {p.get('title','')}")
                if p.get("tool_name"): lines.append(f"*Tool: {p['tool_name']}*")
                if p.get("prompt_text"): lines.append(f"\n```\n{_cut(p['prompt_text'], 1500)}\n```\n")
            lines.append(f"\n🔗 {BASE_URL}/prompts/{prof}/")
            return CallToolResult(content=[TextContent(type="text",text="\n".join(lines))])
        elif name == "get_site_stats":
            # 2026-10-16: every figure is live; if a call fails, the last value read is shown with its date,
            # and a figure never read is left out (no numbers written in the code).
            fresh = await _read_stats()
            stat_lines = []
            for key, label in (("tools", "🔧 Tools"), ("categories", "📂 Categories"),
                               ("connections", "🔗 Computed connections"), ("prompts", "✍️ Prompts"),
                               ("workflows", "🧭 Ready workflow templates")):
                f = _fig(fresh, key)
                if f:
                    stat_lines.append(f"{label}: {f}")
            try:
                gdpr = await _get("/tools/", {"gdpr_compliant": "true", "page_size": 1})
                gdpr_count = gdpr.get("count")
            except Exception:
                gdpr_count = None  # 2026-10-15: no invented number when the API is down
            try:
                eu = await _get("/tools/", {"eu_hosted": "true", "page_size": 1})
                eu_count = eu.get("count")
            except Exception:
                eu_count = None  # 2026-10-15: no invented number when the API is down
            return CallToolResult(content=[TextContent(type="text",text="\n".join([
                "## 📊 GateOnAI Statistics",
                *stat_lines,
                *([f"🛡️ Providers stating GDPR: {gdpr_count:,}"] if gdpr_count is not None else []),
                *([f"🇪🇺 EU hosting stated (provider): {eu_count:,}"] if eu_count is not None else []),
                f"🌐 {BASE_URL}",
            ]))])
        elif name == "get_compatible_tools":
            slug = arguments.get("slug","").lower().strip()
            limit = min(arguments.get("limit", 8), 20)
            d = await _get(f"/io-graph/expand/{slug}/")
            nodes = {n["slug"]: n for n in d.get("nodes", [])}
            center = d.get("center", slug)
            edges = [e for e in d.get("edges", []) if e.get("source") != e.get("target")]
            edges.sort(key=lambda e: e.get("weight", 0), reverse=True)
            edges = edges[:limit]
            if not edges:
                return CallToolResult(content=[TextContent(type="text",text=f"No compatibility data found for '{slug}'. Check the slug is correct via search_ai_tools first.")])
            center_name = nodes.get(center, {}).get("name", slug)
            lines = [f"## 🌐 Tools that may connect with {center_name}",
                     "(GateOnAI IO-Compatibility Graph — computed from automatically assigned input/output tags; not tested)\n"]
            for e in edges:
                other_slug = e["target"] if e["source"] == center else e["source"]
                other = nodes.get(other_slug, {})
                lines.append(f"**{other.get('name', other_slug)}** ({other.get('category','?')}) — connection strength {e.get('weight',0):.1f}")
                lines.append(f"  → {BASE_URL}/tools/{other_slug}")
                lines.append("")
            lines.append(f"🔗 Full interactive graph: {BASE_URL}/graph")
            return CallToolResult(content=[TextContent(type="text",text="\n".join(lines))])
        elif name == "find_ai_pipeline":
            IO_TYPES_MCP = ["text","image","audio","video","data","url","code","pdf","email","social_post","prompt","file"]
            start_type = str(arguments.get("start_type","")).lower().strip()
            goal_type  = str(arguments.get("goal_type","")).lower().strip()
            max_steps    = max(2, min(int(arguments.get("max_steps", 4)), 6))
            alternatives = max(1, min(int(arguments.get("alternatives", 3)), 5))
            free_only    = bool(arguments.get("free_only", False))

            if start_type not in IO_TYPES_MCP:
                return CallToolResult(content=[TextContent(type="text",text=f"Invalid start_type '{start_type}'. Valid types: {', '.join(IO_TYPES_MCP)}")])
            if goal_type not in IO_TYPES_MCP:
                return CallToolResult(content=[TextContent(type="text",text=f"Invalid goal_type '{goal_type}'. Valid types: {', '.join(IO_TYPES_MCP)}")])

            d = await _get("/workflow/find/", {"start": start_type, "goal": goal_type, "steps": max_steps, "limit": alternatives * 2})
            workflows = d.get("workflows", [])
            graph_stats = d.get("graph_stats", {})

            if free_only:
                workflows = [w for w in workflows if all(s.get("pricing_type") in ("free", "freemium") for s in w.get("steps", []))]
            workflows = workflows[:alternatives]

            if not workflows:
                return CallToolResult(content=[TextContent(type="text",text=(
                    f"No computed pipeline found from '{start_type}' to '{goal_type}'"
                    + (" with the free_only filter applied" if free_only else "")
                    + f". This graph currently has {graph_stats.get('edges', 0):,} computed connections "
                    f"across {graph_stats.get('nodes', 0):,} active tools — try a different max_steps value, "
                    f"disable free_only, or explore {BASE_URL}/graph to see the computed connections."
                ))])

            lines = [
                f"# 🔗 AI Pipeline: {start_type} → {goal_type}",
                f"Computed from GateOnAI's IO-Compatibility Graph ({graph_stats.get('edges',0):,} connections "
                f"across {graph_stats.get('nodes',0):,} active tools), from automatically assigned input/output tags; not tested.",
                f"Found {len(workflows)} ranked alternative{'s' if len(workflows) != 1 else ''}:\n",
            ]
            for i, wf in enumerate(workflows, 1):
                steps = wf.get("steps", [])
                lines.append(f"## Option {i} — {len(steps)} step{'s' if len(steps) != 1 else ''} (path score: {wf.get('score', 0):.0f})")
                for s in steps:
                    connects = s.get("connects_via", [])
                    connects_str = f" (connects via: {', '.join(connects)})" if connects else ""
                    lines.append(
                        f"{s['step']}. **{s['name']}** — {s.get('tagline','')} "
                        f"[{s.get('pricing_type','?')}, score {s.get('gateonai_score',0)}/100]{connects_str}"
                    )
                    lines.append(f"   → {BASE_URL}/tools/{s['slug']}")
                lines.append("")
            lines.append(f"🔗 Explore the full graph interactively: {BASE_URL}/graph")
            return CallToolResult(content=[TextContent(type="text",text="\n".join(lines))])
        elif name == "whats_new":
            days = max(1, min(int(arguments.get("days", 7)), 30))
            category = str(arguments.get("category", "")).strip()
            params = {"days": days, "v": 2}  # v: not an answer cached before "total" existed
            if category:
                params["category"] = category
            d = await _get("/tools/whats-new/", params)
            tools = d.get("tools", [])
            cat_label = d.get("category_name") or "all categories"

            if not tools:
                return CallToolResult(content=[TextContent(type="text",text=(
                    f"No new tools found in {cat_label} over the last {days} day(s). "
                    f"Try a longer window with the days parameter, or check {BASE_URL}/browse for the full catalog."
                ))])

            lines = [
                f"# 🆕 New on GateOnAI — {cat_label}, last {days} day(s)",
                (f"{d['total']:,} tools were added in this time. The {len(tools)} newest are listed; use the category parameter to see others.\n"
                 if isinstance(d.get("total"), int) and d["total"] > len(tools) else f"{len(tools)} tool(s) found:\n"),
            ]
            for t in tools:
                lines.append(
                    f"**{t['name']}** ({t.get('category_name','')}) — {t.get('tagline','')} "
                    f"[{t.get('pricing_type','?')}]"
                )
                lines.append(f"  → {BASE_URL}/tools/{t['slug']}")
                lines.append("")
            lines.append(f"🔍 Browse everything: {BASE_URL}/browse")
            return CallToolResult(content=[TextContent(type="text",text="\n".join(lines))])
        elif name == "find_similar_by_philosophy":
            slug = arguments.get("slug","").lower().strip()
            limit = min(arguments.get("limit", 8), 20)
            d = await _get(f"/tools/{slug}/similar-by-meaning/", {"limit": limit})

            if "error" in d:
                return CallToolResult(content=[TextContent(type="text",text=f"Error: {d['error']}")], isError=True)

            results = d.get("results", [])
            if not results:
                return CallToolResult(content=[TextContent(type="text",text=f"No conceptually similar tools found for '{slug}' above the similarity threshold. Try get_compatible_tools instead for structural IO-connections.")])

            lines = [
                f"# 🧭 Tools conceptually similar to {slug}",
                f"({d.get('method', 'semantic embedding similarity')})\n",
            ]
            for r in results:
                lines.append(f"**{r['name']}** ({r.get('category_name','')}) — {r.get('tagline','')} [{r.get('pricing_type','?')}, score {r.get('gateonai_score',0)}/100, similarity {r.get('similarity',0)}]")
                lines.append(f"  → {BASE_URL}/tools/{r['slug']}")
                lines.append("")
            lines.append(f"💡 For connections computed from input/output tags instead of meaning-based similarity, use get_compatible_tools.")
            return CallToolResult(content=[TextContent(type="text",text="\n".join(lines))])
        elif name == "get_market_landscape":
            category = arguments.get("category","").lower().strip()
            d = await _get(f"/tools/market-landscape/{category}/")

            if "error" in d:
                return CallToolResult(content=[TextContent(type="text",text=f"Error: {d['error']}")], isError=True)

            if d.get("tool_count", 0) == 0:
                return CallToolResult(content=[TextContent(type="text",text=f"No active tools currently found in category \'{category}\' on GateOnAI.")])

            stats = d.get("score_stats") or {}
            leaders = d.get("top_scoring_tools", [])

            lines = [
                f"# 📈 Market Landscape — {d['category']}",
                f"**{d['tool_count']} tools** currently active in this category on GateOnAI.\n",
            ]
            if stats:
                lines.append(f"**GateOnAI Score distribution:** avg {stats['average']}, median {stats['median']}, range {stats['min']}-{stats['max']}\n")

            lines.append("")

            lines.append("**Current top-scoring tools:**")
            for t in leaders:
                lines.append(f"- **{t['name']}** ({t['gateonai_score']}/100, {t['pricing_type']}) — {t.get('tagline','')}")
                lines.append(f"  → {BASE_URL}/tools/{t['slug']}")
            lines.append("")
            lines.append(f"⚖️ {d.get('disclaimer','')}")

            return CallToolResult(content=[TextContent(type="text",text="\n".join(lines))])
        elif name == "match_prompt_to_task":
            task = arguments.get("task","").strip()
            limit = min(arguments.get("limit", 5), 10)
            d = await _get("/prompts/match-to-task/", {"task": task, "limit": limit})

            if "error" in d:
                return CallToolResult(content=[TextContent(type="text",text=f"Error: {d['error']}")], isError=True)

            results = d.get("results", [])
            if not results:
                return CallToolResult(content=[TextContent(type="text",text=f"No closely matching prompt found for \'{task}\'. Try different wording, or browse the full library at {BASE_URL}/prompts/.")])

            lines = [f"# 📝 Prompts matching: \"{task}\"\n"]
            for r in results:
                lines.append(f"## {r['title']}")
                lines.append(f"*For {r['profession']}, designed for {r['tool_slug']}*\n")
                lines.append(f"> {r['prompt_text']}\n")
            lines.append(f"⚖️ {d.get('method', '')}")
            lines.append(f"🔍 Full library: {BASE_URL}/prompts/")
            return CallToolResult(content=[TextContent(type="text",text="\n".join(lines))])
        elif name == "get_workflow_template":
            prof = arguments.get("profession","").lower().strip()
            d, prof = await _resolve_workflow_template(prof)
            if d is None:
                return CallToolResult(content=[TextContent(type="text", text=prof)], isError=True)
            steps = d.get("steps", [])
            if not steps:
                return CallToolResult(content=[TextContent(type="text",text=f"No pre-built workflow found for '{prof}'. Try get_ai_workflow with a free-text description instead, or browse {BASE_URL}/workflows for valid profession slugs.")])
            title = d.get("profession", prof.replace("-"," ").title())
            lines = [f"# Pre-Built AI Workflow: {title}", f"Sector: {d.get('sector','')}\n"]
            for s in steps:
                t = s.get("tool", {})
                lines.append(f"**Step {s.get('step_number','?')}: {s.get('action_label','')}**")
                if s.get("purpose"): lines.append(f"  {s['purpose']}")
                if t:
                    lines.append(f"  Tool: {t.get('name','')} ({t.get('pricing_type','?')})" + (f" — Score {t['gateonai_score']}/100" if t.get('gateonai_score') else ""))
                    if t.get("tagline"): lines.append(f"  {t['tagline']}")
                    if t.get("slug"): lines.append(f"  → {BASE_URL}/tools/{t['slug']}")
                lines.append("")
            if d.get("indexable") is False:  # 2026-11-25 P1a: same rule as the page (noindex)
                lines.append("_This plan does not meet GateOnAI's publishing rule yet (its page is not indexed): treat it as a draft._\n")
            lines.append(f"🔗 More workflows: {BASE_URL}/workflows")  # 2026-12-29: /workflows/<slug> is not a page
            return CallToolResult(content=[TextContent(type="text",text="\n".join(lines))])
        else:
            return CallToolResult(content=[TextContent(type="text",text=f"Unknown tool: {name}")], isError=True)
    except Exception as e:
        logger.error(f"{name} failed: {e}")
        return CallToolResult(content=[TextContent(type="text", text=f"Error: {_why_failed(e)}")], isError=True)

# GateOnAI data/scores come from GateOnAI's own automatic method, not a
# guarantee or certification - this notice is embedded directly in every
# MCP tool response (not only shown on the website) so the reminder
# travels with the data itself, regardless of how a downstream AI agent
# processes, summarizes, or re-presents it to its own end user.
_DISCLAIMER = (
    "\n\n---\nGateOnAI data (scores, descriptions, categories) comes from GateOnAI's own automatic method, "
    "based on public information, mostly the provider's own website, at the time of the check. It is not a "
    "guarantee, warranty or certification. Check with the provider before relying on it for any decision."
)

# ── 2026-12-18 "leap" step 1 (claude/mcp-leap-baseline-2026-12-18.md): provenance + shortlist_tools ──
# provenance: an answer can carry where each fact comes from: url, type, label, checked_at. Types:
# provider_site (the provider's own website), provider_statement (a sentence quoted from a provider page),
# registry (official MCP Registry), gateonai_rule (GateOnAI's own published method). Never "verified".
_PROV = contextvars.ContextVar("gai_prov", default=None)
_PROV_TYPES = {"description": "provider_site", "website": "provider_site", "gdpr": "provider_statement",
               "eu": "provider_statement", "mcp": "registry"}


def _prov_add(url, kind, label="", checked_at=None):
    lst = _PROV.get()
    if lst is None or not url or not str(url).startswith(("https://", "http://")):
        return
    item = {"url": str(url)[:500], "type": kind, "label": str(label)[:200],
            "checked_at": str(checked_at)[:10] if checked_at else None}
    if item not in lst and len(lst) < 50:
        lst.append(item)


async def _prov_after(name, arguments, result):
    """get_tool_details: add the tool's Sources (same data as the Sources box on the tool page) + provenance."""
    if name != "get_tool_details" or getattr(result, "is_error", False):
        return result
    slug = _p1d_slug(arguments.get("slug"))
    if not slug:
        return result
    try:
        d = await _p1d_get(f"/tools/{slug}/", ttl=600)
    except Exception as e:
        logger.warning(f"sources for {slug} failed: {e}")
        return result
    lines = []
    for s in (d.get("sources") or [])[:12]:
        if not isinstance(s, dict):
            continue
        url, date, label, text = s.get("url") or "", s.get("date") or "", s.get("label") or "", s.get("text") or ""
        line = f"- {label}: {text}"
        if url:
            line += f" ({url})"
        if date:
            line += f", {date}"
        lines.append(line)
        _prov_add(url, _PROV_TYPES.get(s.get("key"), "gateonai_rule"), f"{label}: {text}", date)
    if lines:
        for block in result.content:
            if getattr(block, "type", None) == "text":
                block.text = block.text + "\n\n### Sources\n" + "\n".join(lines)
                break
    return result


_SHORTLIST_PRICING = ("any", "has_free_plan", "paid")


SHORTLIST_UI_URI = "ui://gateonai/shortlist.html"
SHORTLIST_UI_MIME = "text/html;profile=mcp-app"
_SL = contextvars.ContextVar("gai_sl", default=None)
SHORTLIST_HTML = '<!doctype html>\n<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">\n<title>GateOnAI shortlist</title>\n<style>\n:root{--bg:#ffffff;--card:#f7f7fb;--tx:#16181d;--mu:#5b6478;--bd:#e3e5ee;--ac:#4c3ed9;--chip:#eceafe}\n:root[data-theme=dark]{--bg:#0f1117;--card:#171a23;--tx:#e6e8ef;--mu:#a3abbd;--bd:#262a36;--ac:#a59fff;--chip:#24213f}\n@media (prefers-color-scheme:dark){:root:not([data-theme=light]){--bg:#0f1117;--card:#171a23;--tx:#e6e8ef;--mu:#a3abbd;--bd:#262a36;--ac:#a59fff;--chip:#24213f}}\n*{box-sizing:border-box}html,body{margin:0;background:var(--bg);color:var(--tx);font:14px/1.5 system-ui,-apple-system,Segoe UI,Roboto,sans-serif}\nmain{padding:14px 14px 10px}\nh1{font-size:15px;margin:0 0 2px}.sub{color:var(--mu);font-size:12px;margin:0 0 12px}\n.card{background:var(--card);border:1px solid var(--bd);border-radius:12px;padding:12px 14px;margin:0 0 10px}\n.top{display:flex;gap:8px;align-items:baseline;flex-wrap:wrap}.name{font-weight:700;font-size:15px}\n.chip{background:var(--chip);color:var(--ac);border-radius:999px;padding:1px 8px;font-size:11px;font-weight:600}\n.tag{color:var(--mu);margin:4px 0 6px}ul{margin:4px 0 8px;padding-left:18px}li{margin:3px 0}\nbutton.link{background:none;border:0;padding:0;color:var(--ac);text-decoration:underline;cursor:pointer;font:inherit}\nbutton.open{margin-top:2px;background:var(--ac);color:#fff;border:0;border-radius:8px;padding:6px 10px;font-weight:600;cursor:pointer;font-size:13px}\n:root[data-theme=dark] button.open{color:#0f1117}\n.empty,.note{color:var(--mu);font-size:12px}.src{font-size:12px;color:var(--mu)}.src li{margin:2px 0}\ndetails{margin-top:8px}summary{cursor:pointer;color:var(--mu);font-size:12px}\n</style></head>\n<body><main id="app"><p class="sub" id="status">Loading the shortlist…</p></main>\n<script>\n(function () {\n  "use strict";\n  var nextId = 1, pending = {}, app = document.getElementById("app");\n  function send(msg) { window.parent.postMessage(msg, "*"); }\n  function request(method, params) {\n    var id = nextId++;\n    return new Promise(function (resolve, reject) {\n      pending[id] = { resolve: resolve, reject: reject };\n      send({ jsonrpc: "2.0", id: id, method: method, params: params || {} });\n    });\n  }\n  function notify(method, params) { send({ jsonrpc: "2.0", method: method, params: params || {} }); }\n  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }\n  function isWeb(u) { return /^https?:\\/\\//i.test(u || ""); }\n  function openLink(url) { if (isWeb(url)) request("ui/open-link", { url: url }).catch(function () {}); }\n  function linkify(parent, text) {\n    var re = /(https?:\\/\\/[^\\s)",]+)/g, last = 0, m;\n    while ((m = re.exec(text))) {\n      parent.appendChild(document.createTextNode(text.slice(last, m.index)));\n      var url = m[1].replace(/[.;:]+$/, ""), b = el("button", "link", url.replace(/^https?:\\/\\/(www\\.)?/, ""));\n      b.type = "button"; b.addEventListener("click", function (u) { return function () { openLink(u); }; }(url));\n      parent.appendChild(b); last = m.index + m[1].length;\n    }\n    parent.appendChild(document.createTextNode(text.slice(last)));\n  }\n  function applyTheme(ctx) { if (ctx && (ctx.theme === "dark" || ctx.theme === "light")) document.documentElement.setAttribute("data-theme", ctx.theme); }\n  var lastH = 0;\n  function reportSize() { var h = Math.ceil(app.getBoundingClientRect().height); if (h && h !== lastH) { lastH = h; notify("ui/notifications/size-changed", { width: Math.ceil(app.getBoundingClientRect().width), height: h }); } }\n  function render(result) {\n    var sc = (result && result.structuredContent) || {}, items = Array.isArray(sc.items) ? sc.items : null;\n    app.textContent = "";\n    if (result && result.isError) { app.appendChild(el("p", "empty", (sc.markdown || "The shortlist could not be made.").split("\\n---\\n")[0])); reportSize(); return; }\n    var head = sc.shortlist || {};\n    app.appendChild(el("h1", null, head.title || "Shortlist"));\n    if (head.filters) app.appendChild(el("p", "sub", head.filters));\n    if (!items || !items.length) {\n      app.appendChild(el("p", "empty", head.empty || "No tool matches all filters."));\n    } else {\n      items.forEach(function (it) {\n        var c = el("div", "card"), top = el("div", "top");\n        top.appendChild(el("span", "name", it.name || "?"));\n        if (it.pricing) top.appendChild(el("span", "chip", it.pricing));\n        c.appendChild(top);\n        if (it.tagline) c.appendChild(el("div", "tag", it.tagline));\n        var ul = el("ul");\n        (it.reasons || []).forEach(function (r) { var li = el("li"); linkify(li, String(r)); ul.appendChild(li); });\n        c.appendChild(ul);\n        if (isWeb(it.url)) { var b = el("button", "open", "Open on GateOnAI"); b.type = "button"; b.addEventListener("click", function () { openLink(it.url); }); c.appendChild(b); }\n        app.appendChild(c);\n      });\n    }\n    var prov = Array.isArray(sc.provenance) ? sc.provenance : [];\n    if (prov.length) {\n      var d = el("details"), s = el("summary", null, "Sources (" + prov.length + ")"), ul2 = el("ul", "src");\n      prov.forEach(function (p) { var li = el("li"); linkify(li, (p.label || p.type || "") + (p.checked_at ? " · checked " + p.checked_at : "") + " · " + (p.url || "")); ul2.appendChild(li); });\n      d.appendChild(s); d.appendChild(ul2); d.addEventListener("toggle", reportSize); app.appendChild(d);\n    }\n    if (head.note) app.appendChild(el("p", "note", head.note));\n    reportSize();\n  }\n  window.addEventListener("message", function (ev) {\n    var m = ev.data;\n    if (!m || m.jsonrpc !== "2.0") return;\n    if (m.id != null && pending[m.id] && (m.result !== undefined || m.error !== undefined)) {\n      var p = pending[m.id]; delete pending[m.id]; m.error ? p.reject(m.error) : p.resolve(m.result); return;\n    }\n    if (m.method === "ui/notifications/tool-input") {\n      var st = document.getElementById("status"), a = (m.params && m.params.arguments) || {};\n      if (st && a.task) st.textContent = "Finding tools for \\u201c" + a.task + "\\u201d…";\n    } else if (m.method === "ui/notifications/tool-result") {\n      render(m.params || {});\n    } else if (m.method === "ui/notifications/host-context-changed") {\n      applyTheme(m.params || {});\n    }\n  });\n  if (window.ResizeObserver) new ResizeObserver(reportSize).observe(app);\n  request("ui/initialize", { protocolVersion: "2026-01-26", capabilities: {}, clientInfo: { name: "gateonai-shortlist", version: "1.0.0" },\n                             appCapabilities: { availableDisplayModes: ["inline"] } })\n    .then(function (res) { applyTheme(res && res.hostContext); notify("ui/notifications/initialized", {}); })\n    .catch(function () { notify("ui/notifications/initialized", {}); });\n})();\n</script></body></html>\n'


def _shortlist_tool_def():
    return Tool(
        **{"_meta": {"ui": {"resourceUri": SHORTLIST_UI_URI}}},  # 2026-12-18 MCP App
        name="shortlist_tools", title="Shortlist AI Tools for a Task",
        annotations={"readOnlyHint": True, "openWorldHint": True, "destructiveHint": False, "idempotentHint": True},
        description=("A short list of AI tools for a task in one call, with optional filters: the provider states EU "
                     "data hosting, the provider's pages refer to the GDPR, the tool has an official MCP server in the "
                     "MCP Registry, and the pricing model. Each tool comes with the reasons it is on the list and the "
                     "source of each fact (provider page and check date). Uses GateOnAI's semantic search. Provider "
                     "statements are what the provider writes on its own website, not checks by GateOnAI."),
        inputSchema={"type": "object", "properties": {
            "task": {"type": "string", "description": "What the user wants to do, e.g. 'transcribe sales calls'"},
            "eu_hosting_stated": {"type": "boolean", "default": False,
                                  "description": "Only tools whose provider states EU data hosting"},
            "gdpr_referred": {"type": "boolean", "default": False,
                              "description": "Only tools whose provider pages refer to the GDPR"},
            "has_mcp_server": {"type": "boolean", "default": False,
                               "description": "Only tools with an official MCP server (MCP Registry, the tool's own domain)"},
            "pricing": {"type": "string", "enum": list(_SHORTLIST_PRICING), "default": "any",
                        "description": "Pricing model: any, has_free_plan (free or freemium) or paid"},
            "limit": {"type": "integer", "default": 5, "description": "How many tools, 1 to 10 (default 5)"}},
            "required": ["task"]},
    )


async def _sl_facts(t):
    """EU / GDPR / MCP / pricing for one search result; the detail API only when the result lacks a field."""
    need = ("eu_hosted", "gdpr_compliant", "mcp_registry_name", "pricing_type")
    if all(k in t for k in need):
        return t
    slug = _p1d_slug(t.get("slug"))
    if not slug:
        return t
    try:
        d = await _p1d_get(f"/tools/{slug}/", ttl=3600)
    except Exception:
        return t
    return {**d, **{k: v for k, v in t.items() if v not in (None, "")}}


def _cut(s, n=200):
    """The provider's sentence; a longer one ends at a whole word with an ellipsis."""
    return s if len(s) <= n else s[:n].rsplit(" ", 1)[0].rstrip(" ,;:") + "…"


def _sl_src(page, checked):
    if not page:
        return ""
    return f" (source: {page}" + (f", checked {checked}" if checked else "") + ")"


async def _shortlist_call(a):
    task = str(a.get("task") or "").strip()[:200]
    if not task:
        return _p1d_text("Error: 'task' is required, e.g. task='transcribe sales calls'.", True)
    try:
        limit = max(1, min(int(a.get("limit") or 5), 10))
    except (TypeError, ValueError):
        limit = 5
    want_eu = bool(a.get("eu_hosting_stated"))
    want_gdpr = bool(a.get("gdpr_referred"))
    want_mcp = bool(a.get("has_mcp_server"))
    pricing = str(a.get("pricing") or "any").lower()
    if pricing not in _SHORTLIST_PRICING:
        return _p1d_text("Error: pricing must be one of: any, has_free_plan, paid.", True)
    try:
        only = [k for k, on in (("eu", want_eu), ("gdpr", want_gdpr), ("mcp", want_mcp)) if on]
        d = await _post("/semantic-search/", {"query": task, "explain": False, **({"only": only} if only else {})})
        cands = (d.get("results") or [])[:30]
        eu_rows = {r.get("slug"): r for r in ((await _eu_rows()).get("results") or [])}
    except Exception as e:
        return _p1d_text(f"Error: {_why_failed(e)}", True)
    out = []
    dropped = {"EU hosting": 0, "GDPR": 0, "MCP server": 0, "pricing": 0}
    # 2027-01-01: with a filter the search itself looks only among the tools that pass it; the keyword search adds
    # candidates when that gives fewer tools than asked for
    if (want_eu or want_gdpr or want_mcp) and len(cands) < limit:
        p = {"search": task, "page_size": 30, "ordering": "-gateonai_score"}
        if want_eu: p["eu_hosted"] = "true"
        if want_gdpr: p["gdpr_compliant"] = "true"
        if want_mcp: p["has_mcp"] = "true"
        try:
            seen = {c.get("slug") for c in cands}
            extra = [c for c in ((await _p1d_get("/tools/", p, ttl=900)).get("results") or []) if c.get("slug") not in seen]
            for c in extra:
                c["_via"] = "keyword"
            cands = cands + extra
        except Exception as e:
            logger.warning(f"shortlist keyword candidates failed: {e}")
    for t in cands:
        f = await _sl_facts(t)
        f["_via"] = t.get("_via", "semantic")
        pt = str(f.get("pricing_type") or "").lower()
        if want_eu and not f.get("eu_hosted"):
            dropped["EU hosting"] += 1
            continue
        if want_gdpr and not f.get("gdpr_compliant"):
            dropped["GDPR"] += 1
            continue
        if want_mcp and not f.get("mcp_registry_name"):
            dropped["MCP server"] += 1
            continue
        if pricing == "has_free_plan" and pt not in ("free", "freemium"):
            dropped["pricing"] += 1
            continue
        if pricing == "paid" and (not pt or pt in ("free", "freemium")):
            dropped["pricing"] += 1
            continue
        out.append(f)
        if len(out) >= limit:
            break
    filt = [label for label, on in (("provider states EU hosting", want_eu), ("GDPR referred to", want_gdpr),
                                    ("official MCP server", want_mcp)) if on]
    if pricing != "any":
        filt.append("has a free plan" if pricing == "has_free_plan" else "paid plan")
    _items = []  # 2026-12-18 data for the MCP App view
    lines = [f'## Shortlist for "{task}": {len(out)} tool{"" if len(out) == 1 else "s"}',
             f"Filters: {', '.join(filt) or 'none'} · candidates read: {len(cands)} from GateOnAI's search", ""]
    for i, t in enumerate(out, 1):
        slug, name = t.get("slug", ""), t.get("name", "?")
        r = eu_rows.get(slug) or {}
        checked = r.get("checked_at")
        lines.append(f"### {i}. {name} ({t.get('pricing_type') or '?'})")
        if t.get("tagline"):
            lines.append(str(t["tagline"])[:200])
        why = [f'matches "{task}" in GateOnAI\'s ' + ("keyword search" if t.get("_via") == "keyword" else "semantic search")]
        if t.get("eu_hosted"):
            s = (r.get("eu_text") or "").strip()
            why.append("provider states EU data hosting" + (f': "{_cut(s)}"' if s else "") + _sl_src(r.get("eu_page"), checked))
            _prov_add(r.get("eu_page"), "provider_statement", f"EU hosting statement: {name}", checked)
        if t.get("gdpr_compliant"):
            page = r.get("gdpr_page") or t.get("gdpr_source_url") or ""
            why.append("provider's page refers to the GDPR" + _sl_src(page, checked))
            _prov_add(page, "provider_statement", f"GDPR reference: {name}", checked)
        if t.get("mcp_registry_name"):
            ep = str(t.get("mcp_remote_url") or "")
            why.append(f"official MCP server in the MCP Registry: {t['mcp_registry_name']}"
                       + (f" (endpoint {ep})" if ep and "{" not in ep else ""))
            _prov_add("https://registry.modelcontextprotocol.io/", "registry", f"MCP Registry entry: {t['mcp_registry_name']}")
        if t.get("gateonai_score"):
            why.append(f"GateOnAI Score {t['gateonai_score']}/100 (GateOnAI's own automatic method: {BASE_URL}/how-we-score)")
            _prov_add(f"{BASE_URL}/how-we-score", "gateonai_rule", "GateOnAI Score method")
        lines.append("Why it is on the list:")
        lines += [f"- {w}" for w in why]
        _items.append({"name": name, "slug": slug, "pricing": t.get("pricing_type") or "",
                       "tagline": str(t.get("tagline") or "")[:200], "reasons": why,
                       "url": f"{BASE_URL}/tools/{slug}" if slug else ""})
        if slug:
            lines.append(f"→ {BASE_URL}/tools/{slug}")
        lines.append("")
    if not out:
        if not cands:
            lines.append(f"No tools found for '{task}'. Try other words.")
        else:
            worst = max(dropped, key=dropped.get)
            lines.append(f"No tool matches all filters. The '{worst}' filter removed the most candidates "
                         f"({dropped[worst]} of {len(cands)}); try without it, or use search_ai_tools.")
    lines.append("Order: GateOnAI's search for the task (semantic first, then keyword matches when a filter is on), not a ranking of quality. Provider statements are "
                 "what the provider writes on its own website at the check date, not checks by GateOnAI.")
    _SL.set({"items": _items, "shortlist": {"title": lines[0].lstrip("# "), "filters": lines[1],
             "note": lines[-1], "empty": next((l for l in lines if l.startswith("No tool")), "")}})
    return _p1d_text("\n".join(lines))


async def call_tool(ctx, params):
    name, arguments = params.name, (params.arguments or {})
    _PROV.set([])  # 2026-12-18: provenance collected during this call
    _SL.set(None)  # 2026-12-18: MCP App data
    # Record usage first (independent of whether the call itself
    # succeeds or fails below) - a failed call is still a real signal
    # that someone is actively using this tool.
    asyncio.create_task(_record_tool_call(name, _client_label(ctx)))
    if name == 'shortlist_tools':  # 2026-12-18
        result = await _shortlist_call(arguments)
    elif _p1d_handles(name, arguments):  # 2026-11-26 P1d
        result = await _p1d_call(name, arguments)
    else:
        result = await _call_tool_impl(name, arguments)
    result = await _p1d_after(name, arguments, result)
    result = await _prov_after(name, arguments, result)  # 2026-12-18: Sources for get_tool_details
    try:
        for block in result.content:
            if getattr(block, "type", None) == "text":
                block.text = block.text + _DISCLAIMER
    except Exception as e:
        logger.error(f"failed to append disclaimer: {e}")
    text = "\n".join(b.text for b in result.content if getattr(b, "type", None) == "text")
    links = [u.rstrip(".,;:_*") for u in _LINK_RE.findall(text)]
    result.structured_content = {"tool": name, "markdown": text, "links": list(dict.fromkeys(links))[:50],
                                 "is_error": bool(getattr(result, "is_error", False)),
                                 "provenance": list(_PROV.get() or [])}  # 2026-12-18
    if _SL.get():
        result.structured_content.update(_SL.get())  # 2026-12-18 shortlist_tools: data for the MCP App view
    return result

_PUBLIC_1H = CacheHint(ttl_ms=3600000, scope="public")  # lists change only with a release
server = Server(
    "gateonai", version=SERVER_VERSION, instructions=SERVER_INSTRUCTIONS, website_url=BASE_URL,
    cache_hints={"tools/list": _PUBLIC_1H, "prompts/list": _PUBLIC_1H, "resources/list": _PUBLIC_1H,
                 "resources/templates/list": _PUBLIC_1H, "server/discover": _PUBLIC_1H},
    on_list_tools=list_tools, on_call_tool=call_tool, on_list_resources=list_resources,
    on_read_resource=read_resource, on_subscribe_resource=subscribe_resource,
    on_unsubscribe_resource=unsubscribe_resource, on_list_prompts=list_prompts, on_get_prompt=get_prompt,
)

def _get_init_opts():
    opts = server.create_initialization_options()
    capabilities = opts.capabilities
    # The installed mcp SDK hardcodes subscribe=False in get_capabilities();
    # override it here since we do implement subscribe_resource/
    # unsubscribe_resource handlers and genuinely support subscriptions.
    if capabilities.resources is not None:
        capabilities.resources.subscribe = True
    return opts

async def main():
    transport="stdio"; port=8765
    if "--transport" in sys.argv:
        i=sys.argv.index("--transport")
        if i+1<len(sys.argv): transport=sys.argv[i+1]
    if "--port" in sys.argv:
        i=sys.argv.index("--port")
        if i+1<len(sys.argv): port=int(sys.argv[i+1])

    if transport in ("sse", "http"):
        from starlette.applications import Starlette
        from starlette.routing import Route, Mount
        from starlette.requests import Request
        from starlette.responses import Response
        import uvicorn

        # SSE (backward compat)
        from mcp.server.sse import SseServerTransport
        sse = SseServerTransport("/mcp/messages/")

        async def handle_sse(request):
            async with sse.connect_sse(request.scope, request.receive, request._send) as streams:
                await server.run(streams[0], streams[1], _get_init_opts())
            return Response()  # 2026-11-26 P2: Starlette needs a response when the SSE client leaves

        # Streamable HTTP (new standard)
        from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
        session_manager = StreamableHTTPSessionManager(
            app=server,
            json_response=True,  # 2026-11-26 P2: plain JSON answers; clients that accept only application/json work too
            stateless=True,
        )

        async def handle_streamable_http(scope, receive, send):
            await session_manager.handle_request(scope, receive, send)

        @contextlib.asynccontextmanager
        async def lifespan(app):
            async with session_manager.run():
                listener_task = asyncio.create_task(_redis_subscription_listener())
                logger.warning(f"GateOnAI MCP running on port {port} (SSE + Streamable HTTP)")
                try:
                    yield
                finally:
                    listener_task.cancel()

        app = Starlette(
            lifespan=lifespan,
            routes=[
                Route("/mcp/sse", endpoint=handle_sse),
                Mount("/mcp/messages/", app=sse.handle_post_message),
                Mount("/mcp/", app=handle_streamable_http),
            ]
        )

        cfg = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")  # 2026-11-25: nginx is the only way in
        await uvicorn.Server(cfg).serve()
    else:
        async with stdio.stdio_server() as (r,w):
            await server.run(r, w, _get_init_opts())

def main_sync():
    """Entry point for the `gateonai-mcp` command (pip/uvx installs)."""
    asyncio.run(main())


if __name__=="__main__":
    asyncio.run(main())
