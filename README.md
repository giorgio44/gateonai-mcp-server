# GateOnAI MCP Server

<!-- mcp-name: io.github.giorgio44/gateonai-mcp -->

[![Release](https://img.shields.io/github/v/release/giorgio44/gateonai-mcp-server?label=release&color=6c63ff)](https://modelcontextprotocol.io)
[![PyPI](https://img.shields.io/pypi/v/gateonai-mcp-server?color=6c63ff)](https://pypi.org/project/gateonai-mcp-server/)
[![Python](https://img.shields.io/badge/Python-3.10%2B-blue)](https://python.org)
[![License](https://img.shields.io/badge/License-MIT-green)](LICENSE)
[![Platform](https://img.shields.io/badge/Platform-gateonai.com-6c63ff)](https://www.gateonai.com)
<!-- Live numbers: read from the GateOnAI API every time this page is viewed (never hardcoded) -->
![AI tools](https://img.shields.io/badge/dynamic/json?color=6c63ff&url=https%3A%2F%2Fwww.gateonai.com%2Fapi%2Fhomepage%2F&query=%24.stats.tools_count&label=AI%20tools) ![Categories](https://img.shields.io/badge/dynamic/json?color=6c63ff&url=https%3A%2F%2Fwww.gateonai.com%2Fapi%2Fhomepage%2F&query=%24.stats.categories_count&label=categories) ![Connections](https://img.shields.io/badge/dynamic/json?color=6c63ff&url=https%3A%2F%2Fwww.gateonai.com%2Fapi%2Fhomepage%2F&query=%24.stats.connections_count&label=IO%20connections) ![Prompts](https://img.shields.io/badge/dynamic/json?color=6c63ff&url=https%3A%2F%2Fwww.gateonai.com%2Fapi%2Fprompts%2Fstats%2F&query=%24.total_prompts&label=prompts)


**The official MCP server for [GateOnAI](https://www.gateonai.com) — the AI Decision Platform for Business.**

What AI companies say about their tools. With the source and the date. Try this question first:

> Which AI tools for customer support have a provider that states EU data hosting? Show me the sentence, the source and the date.

Connect Claude, Cursor, Windsurf, and any MCP-compatible AI client to a live database of **thousands of listed AI tools**, a graph of **computed tool connections** (from automatically assigned input/output tags; not tested), and a prompt library of **thousands of prompts across dozens of professions**.

No API key required. No registration. Works out of the box.

---

## Prompts

Ready-made starting points; MCP clients show them as commands (for example with `/` in Claude Desktop).

| Prompt | Arguments | What it does |
|---|---|---|
| `find_ai_tool` | `task`, optional `budget` | Searches, compares the closest candidates and explains how each one fits the task |
| `build_ai_workflow` | `goal`, optional `profession` | Plans one tool per step and returns a shareable board link |
| `compare_tools` | `tools` | Pricing model, strengths and which use case each tool suits |

## Tools

| Tool | Description |
|------|-------------|
| `search_ai_tools` | Search GateOnAI's database of thousands of listed AI tools. |
| `get_ai_workflow` | Generate a step-by-step AI workflow for any profession, role, or business task. |
| `compare_ai_tools` | Compare two or three AI tools side by side from GateOnAI data: pricing model, category, GateOnAI Score, pros and cons. |
| `get_tool_details` | Get comprehensive details about a specific AI tool by its URL slug. |
| `get_trending_tools` | Get AI tools that are trending on GateOnAI by a fixed rule: at least 3 clicks to the tool's own website from GateOnAI visitors in the last 7 days (bots not counted). |
| `get_eu_gdpr_tools` | Find AI tools whose providers, on their own websites, refer to the GDPR or state EU data hosting. |
| `get_prompts_for_profession` | Get ready-to-use AI prompts for a specific profession from GateOnAI's library of thousands of prompts across many professions. |
| `get_site_stats` | Get current live statistics about the GateOnAI platform including total listed tools, categories, tool compatibility connections, and prompt library size. |
| `get_compatible_tools` | Find AI tools that may connect with a given tool, based on GateOnAI's IO-Compatibility Graph - computed automatically by matching the input/output content types (text, image, audio, video, code, etc.) that GateOnAI assig |
| `find_ai_pipeline` | Find a computed sequence of AI tools that gets you from one type of content to another - e.g. audio to a finished blog post, or a single image to a full video. |
| `whats_new` | See AI tools recently added to GateOnAI - based on the dates the tools were added, not a guess or a static list. |
| `find_similar_by_philosophy` | Find AI tools whose name and tagline are close in meaning to those of a given tool, by semantic embedding similarity (MiniLM), not by shared category or by input/output types. |
| `get_market_landscape` | A computed statistical snapshot of one GateOnAI category: live tool count, GateOnAI Score distribution (average/median/min/max) and current top-scoring tools. |
| `match_prompt_to_task` | Given a free-text description of a task (e.g. 'write a cold email to a client'), finds the closest existing prompt(s) from GateOnAI's prompt library using BM25 full-text search - not a semantic guess or an invented relev |
| `get_workflow_template` | Get one of GateOnAI's pre-built, ready-made AI workflows for a specific profession - a deterministic, ordered sequence of steps each matched to a tool by category and GateOnAI Score, regenerated live from current tool data. |
| `build_workflow_board` | Turn a goal described in plain language into a GateOnAI Workbench board: tools from the GateOnAI catalog, connected step by step when they form a workflow. |
| `analyze_ai_stack` | Automated observations about a set of AI tools (2-40 GateOnAI tool slugs): tools not currently listed, category overlaps, data connections in GateOnAI's IO-compatibility graph, and (My AI Stack DNA) what the stack can ma |
| `browse_categories` | All GateOnAI categories with their tool counts, or the tools of one category ordered by GateOnAI Score (free_only=true: the category's free-plan list). |
| `find_tools_for_task` | GateOnAI's use-case pages (/ai-tool-for/...): the tools listed for one task such as 'blog writing' or '3d image generation'. |
| `get_alternatives` | Listed AI tools with a similar purpose to one tool (the site's /alternatives/ page): pricing model, category, GateOnAI Score. |
| `get_ai_stack_page` | GateOnAI's AI stack pages (/ai-stack-for/...): a step-by-step plan of listed tools for one audience, such as content creators or designers. |
| `get_stack_for_role` | My AI Stack: the listed tools and steps that GateOnAI's My AI Stack page shows for one job role (thousands of roles across sectors). |
| `get_best_for` | Top listed tools by GateOnAI Score for one goal (e.g. writing, images, coding) or for one category. |
| `read_guides` | GateOnAI's guides and weekly notes (the blog): list or search them, or read one by slug - sections, the start of the text, the tools it names and the link to the full text. |
| `get_community_workflows` | Workflow boards shared on GateOnAI (by GateOnAI or by visitors who chose to share them): title, steps, tools and how often they were copied. |
| `shortlist_tools` | A short list (1 to 10) of AI tools for one task, with the reason each tool is on it and the provider pages each fact comes from. Optional filters: EU hosting stated by the provider, provider pages that refer to the GDPR, official MCP server, pricing model. In hosts that support MCP Apps it opens as an interactive card. |

## Structured output

Every tool declares the same `outputSchema` and returns `structuredContent`:

| Field | Type | Description |
|-------|------|-------------|
| `tool` | string | Name of the tool that produced the result |
| `markdown` | string | The full result as Markdown (same as the text content) |
| `links` | array of string | gateonai.com URLs referenced in the result |
| `is_error` | boolean | True if the tool could not complete the request |

## Installation

### Option 1 - hosted, nothing to install

Clients that support remote MCP servers (Streamable HTTP) can connect to the hosted server:

```
https://www.gateonai.com/mcp/
```

### Option 2 - from PyPI (recommended for local use)

```bash
pip install gateonai-mcp-server
gateonai-mcp
```

Or run it without installing, with [uv](https://docs.astral.sh/uv/):

```bash
uvx --from gateonai-mcp-server gateonai-mcp
```

Requires Python 3.10+.

### Option 3 - from source

```bash
git clone https://github.com/giorgio44/gateonai-mcp-server.git
cd gateonai-mcp-server
pip install -r requirements.txt
python gateonai_mcp_server.py
```

---

## Claude Desktop Configuration

Edit `~/Library/Application Support/Claude/claude_desktop_config.json` (macOS) or `%APPDATA%\Claude\claude_desktop_config.json` (Windows):

```json
{
  "mcpServers": {
    "gateonai": {
      "command": "uvx",
      "args": ["--from", "gateonai-mcp-server", "gateonai-mcp"]
    }
  }
}
```

After `pip install gateonai-mcp-server` you can use `"command": "gateonai-mcp"` with no `args` instead.
Restart Claude Desktop. You should see the GateOnAI tools available in your conversation.

---

## Cursor Configuration

Edit `~/.cursor/mcp.json`:

```json
{
  "mcpServers": {
    "gateonai": {
      "command": "uvx",
      "args": ["--from", "gateonai-mcp-server", "gateonai-mcp"]
    }
  }
}
```

---

## Claude Code Configuration

```bash
claude mcp add gateonai -- uvx --from gateonai-mcp-server gateonai-mcp
```

Or connect to the hosted server:

```bash
claude mcp add --transport http gateonai https://www.gateonai.com/mcp/
```

---

## Usage Examples

Once connected, ask your AI assistant naturally:

```
"Which AI tools for customer support have a provider that states EU data hosting? Show me the sentence, the source and the date."
→ Uses: shortlist_tools

"Find free AI tools for video editing"
→ Uses: search_ai_tools

"Build me an AI workflow for a freelance graphic designer"
→ Uses: get_ai_workflow

"Compare ChatGPT vs Claude"
→ Uses: compare_ai_tools

"Tell me everything about Midjourney"
→ Uses: get_tool_details

"What AI tools are trending right now?"
→ Uses: get_trending_tools

"Find AI tools for legal teams whose providers state EU hosting"
→ Uses: get_eu_gdpr_tools

"Give me 5 ready-to-use prompts for a marketing manager"
→ Uses: get_prompts_for_profession

"How many tools does GateOnAI have?"
→ Uses: get_site_stats
```

---

## Tool Reference

### `search_ai_tools`

Search GateOnAI's database of thousands of listed AI tools. Find tools by name, use case, category, pricing model, or GDPR info on the provider's page. Returns tool names, descriptions, pricing, GateOnAI scores, and direct URLs.

**Parameters:**
- `query` (string, required): Search term — tool name, use case, or description. Examples: 'video editing', 'code assistant', 'ChatGPT alternatives'
- `category` (string, optional): Filter by category slug. Examples: 'writing-assistant', 'development', 'image-generation', 'video-creation', 'marketing'
- `pricing` (string, optional): Filter by pricing model: free, freemium, paid, or free_trial
- `gdpr_only` (boolean, optional): Set to true to return only tools whose provider pages refer to the GDPR
- `eu_hosted_only` (boolean, optional): Set to true to return only tools whose providers state EU hosting
- `limit` (integer, optional): Number of results to return (default: 10, max: 24)


### `get_ai_workflow`

Generate a step-by-step AI workflow for any profession, role, or business task. Uses GateOnAI's compatibility graph of thousands of computed tool connections to suggest a tool sequence. The goal text may be sent to an AI model provider (Groq) to plan the steps, and may be kept with its result for up to 6 hours.

**Parameters:**
- `query` (string, required): Describe your role, profession, or goal. Examples: 'freelance graphic designer building a client workflow', 'startup founder automating customer support', 'marketing manager creating YouTube content'


### `compare_ai_tools`

Compare two or three AI tools side by side from GateOnAI data: pricing model, category, GateOnAI Score, pros and cons. GateOnAI does not pick a winner. The GateOnAI Score follows GateOnAI's own automatic method, not a universal ranking.

**Parameters:**
- `tool1_slug` (string, required): URL slug of the first tool to compare. Examples: 'chatgpt', 'claude', 'midjourney', 'jasper'
- `tool2_slug` (string, required): URL slug of the second tool to compare. Examples: 'google-gemini', 'dall-e-3', 'elevenlabs', 'notion'
- `tool3_slug` (string, optional): Optional third tool slug for a 3-way comparison (e.g. 'perplexity')


### `get_tool_details`

Get comprehensive details about a specific AI tool by its URL slug. Returns the description, pricing model, GateOnAI Score breakdown, pros and cons, GDPR / EU-hosting statements from the provider's own page, and FAQ.

**Parameters:**
- `slug` (string, required): URL slug of the AI tool. Examples: 'chatgpt', 'midjourney', 'notion', 'github-copilot', 'claude'
- `include` (array, optional): Optional extra sections: use_cases (use-case pages listing it), guides (GateOnAI guides that mention it), prompts (prompt counts by profession), dna (input/output tags and connections)


### `get_trending_tools`

Get AI tools that are trending on GateOnAI by a fixed rule: at least 3 clicks to the tool's own website from GateOnAI visitors in the last 7 days (bots not counted). The list can be short or empty; the answer then says so.

**Parameters:**
- `limit` (integer, optional): Number of trending tools to return (default: 10, max: 20)


### `get_eu_gdpr_tools`

Find AI tools whose providers, on their own websites, refer to the GDPR or state EU data hosting. Each result quotes the provider's own sentence, links the source page and gives the date of GateOnAI's automatic check (about monthly). These are provider statements, not an audit, verification or certification by GateOnAI - check the provider's current documents before relying on them.

**Parameters:**
- `standard` (string, optional): Which statement: 'gdpr' for tools whose provider pages refer to the GDPR, 'eu_hosted' for tools whose providers state EU hosting
- `query` (string, optional): Optional: words to match in the tool name or tagline, e.g. 'transcription' or 'chatbot'
- `category` (string, optional): Optional category filter. Examples: 'writing-assistant', 'development', 'marketing', 'legal-ai'
- `limit` (integer, optional): Number of results to return (default: 10, max: 24)


### `shortlist_tools`

A short list of AI tools for one task. Each tool comes with the reasons it is on the list and the provider pages
each fact comes from (`provenance`: url, type, label, checked_at).

- Inputs: `task` (required, plain text), `eu_hosting_stated`, `gdpr_referred`, `has_mcp_server` (true/false),
  `pricing` (`any`, `has_free_plan`, `paid`), `limit` (1 to 10, default 5).
- Output: text plus `structuredContent` with `items` (name, slug, pricing, tagline, reasons, url), `provenance` and `shortlist`.
- The reasons repeat what the provider's own pages state. GateOnAI does not judge legal conformity.
- MCP App: the tool declares `_meta.ui.resourceUri` = `ui://gateonai/shortlist.html` (`text/html;profile=mcp-app`).
  Hosts that support MCP Apps show the list as a card; other hosts use the text. Provider text is inserted as text, never as HTML.

### `get_prompts_for_profession`

Get ready-to-use AI prompts for a specific profession from GateOnAI's library of thousands of prompts across many professions. Works with ChatGPT, Claude, Gemini, and other LLMs.

**Parameters:**
- `profession` (string, required): Profession slug. Examples: 'marketer', 'software-developer', 'designer', 'writer', 'content-creator', 'photographer', 'teacher', 'lawyer', 'doctor', 'entrepreneur'
- `limit` (integer, optional): Number of prompts to return (default: 5, max: 20)


### `get_site_stats`

Get current live statistics about the GateOnAI platform including total listed tools, categories, tool compatibility connections, and prompt library size.

**Parameters:**
- `include_site_map` (boolean, optional): Also list the site's sections with page counts and example links


### `get_compatible_tools`

Find AI tools that may connect with a given tool, based on GateOnAI's IO-Compatibility Graph - computed automatically by matching the input/output content types (text, image, audio, video, code, etc.) that GateOnAI assigns to each tool. The tags are assigned automatically and can be wrong; connections are not tested. Answers questions like 'what tools work well with ChatGPT' or 'what can I feed ChatGPT's output into'. The graph has thousands of computed connections. Without a slug: an overview of the whole graph and its most connected tools.

**Parameters:**
- `slug` (string, optional): URL slug of the AI tool to find connections for. Examples: 'chatgpt', 'midjourney', 'claude'
- `limit` (integer, optional): Number of connected tools to return (default: 8, max: 20)


### `find_ai_pipeline`

Find a computed sequence of AI tools that gets you from one type of content to another - e.g. audio to a finished blog post, or a single image to a full video. Powered by GateOnAI's IO-Compatibility Graph combined with a PostgreSQL recursive path-finding engine (not an LLM improvising) - each step is a listed tool whose tagged output type matches the next tool's tagged input type. The tags are assigned automatically and the pipelines are not tested. Returns multiple ranked alternative pipelines, each scored on tool quality and path length, so you can compare a fast 2-step option against a more thorough 4-step one. Valid content types: text, image, audio, video, data, url, code, pdf, email, social_post, prompt, file.

**Parameters:**
- `start_type` (string, required): The type of content you are starting with
- `goal_type` (string, required): The type of content you want to end up with
- `max_steps` (integer, optional): Maximum number of tools in the chain (2-6, default 4)
- `alternatives` (integer, optional): Number of alternative pipelines to return (1-5, default 3)
- `free_only` (boolean, optional): If true, only return pipelines where every single tool in the chain is free or freemium


### `whats_new`

See AI tools recently added to GateOnAI - based on the dates the tools were added, not a guess or a static list. Optionally filter by category. Useful for staying current on new tool launches or checking what's new in a specific space (e.g. new AI Agents tools this week).

**Parameters:**
- `days` (integer, optional): How many days back to look (1-30, default 7)
- `category` (string, optional): Optional category slug to filter by, e.g. 'ai-agents', 'marketing', 'design'. Omit to see all categories.


### `find_similar_by_philosophy`

Find AI tools whose name and tagline are close in meaning to those of a given tool, by semantic embedding similarity (MiniLM), not by shared category or by input/output types. Answers questions like 'which tools are like X'.

**Parameters:**
- `slug` (string, required): URL slug of the AI tool to find similar tools for. Examples: 'chatgpt', 'midjourney', 'notion'
- `limit` (integer, optional): Number of similar tools to return (default: 8, max: 20)


### `get_market_landscape`

A computed statistical snapshot of one GateOnAI category: live tool count, GateOnAI Score distribution (average/median/min/max) and current top-scoring tools. Every number is computed directly from live catalog data at request time - never a prediction, estimate, or industry-wide claim beyond what GateOnAI itself catalogs.

**Parameters:**
- `category` (string, required): Category slug, e.g. 'ai-agents', 'design', 'marketing', 'writing-assistant'. An unknown slug returns an error message.


### `match_prompt_to_task`

Given a free-text description of a task (e.g. 'write a cold email to a client'), finds the closest existing prompt(s) from GateOnAI's prompt library using BM25 full-text search - not a semantic guess or an invented relevance score. Each result includes the actual prompt text, which tool it's designed for, and the profession it comes from.

**Parameters:**
- `task` (string, required): Free-text description of the task, e.g. 'write a cold email to a client' or 'summarize a legal contract'
- `limit` (integer, optional): Number of matching prompts to return (1-10, default 5)


### `get_workflow_template`

Get one of GateOnAI's pre-built, ready-made AI workflows for a specific profession - a deterministic, ordered sequence of steps each matched to a tool by category and GateOnAI Score, regenerated live from current tool data. It returns an existing template for a known profession and does not generate a new plan from free text.

**Parameters:**
- `profession` (string, required): Profession slug. Examples: 'blogger', 'general-contractor', 'marketing-manager', 'software-developer', '3d-artist'. A job title in words is matched to the closest template.


### `build_workflow_board`

Turn a goal described in plain language into a GateOnAI Workbench board: tools from the GateOnAI catalog, connected step by step when they form a workflow. Returns the steps and a share link that contains the board itself; GateOnAI does not store the board. The goal text may be sent to an AI model provider (Groq) to plan the steps, and may be kept with its result for up to 6 hours. The user can open the link, clone the board into their own Workbench and share it. The board is a visual workflow that can be opened and edited.

**Parameters:**
- `goal` (string, required): What the user wants to achieve, e.g. 'turn podcast episodes into blog posts and short social clips'


### `analyze_ai_stack`

Automated observations about a set of AI tools (2-40 GateOnAI tool slugs): tools not currently listed, category overlaps, data connections in GateOnAI's IO-compatibility graph, and (My AI Stack DNA) what the stack can make together by input/output type, output types none of the tools gives with the highest-scored tools that could fill them, tools with identical inputs and outputs, and facts (EU hosting stated by the provider, listed MCP server). A connection means one tool gives out a type the other takes in (GateOnAI tags), not a confirmed integration. Observations from GateOnAI data only - not recommendations and not judgments about any provider.

**Parameters:**
- `tool_slugs` (array, required): GateOnAI tool slugs, e.g. ['chatgpt', 'elevenlabs', 'opus-clip'] (slugs appear in search results and tool URLs)


### `browse_categories`

All GateOnAI categories with their tool counts, or the tools of one category ordered by GateOnAI Score (free_only=true: the category's free-plan list). Same data as the site's category pages. Pricing model only, never prices.

**Parameters:**
- `category` (string, optional): Category slug, e.g. 'ai-agents'. Leave out for the list of categories.
- `free_only` (boolean, optional): Only tools with a free plan (the site's free-tools list)
- `limit` (integer, optional): How many tools / items to return (default 10)


### `find_tools_for_task`

GateOnAI's use-case pages (/ai-tool-for/...): the tools listed for one task such as 'blog writing' or '3d image generation'. Give words or a slug; without a task you get the popular use cases. Pages that do not meet GateOnAI's publishing rule are marked as drafts.

**Parameters:**
- `task` (string, optional): Task words or use-case slug, e.g. 'transcribe meetings' or 'blog-writing'
- `limit` (integer, optional): How many tools / items to return (default 10)


### `get_alternatives`

Listed AI tools with a similar purpose to one tool (the site's /alternatives/ page): pricing model, category, GateOnAI Score. GateOnAI does not pick a winner.

**Parameters:**
- `slug` (string, required): Tool slug, e.g. 'chatgpt', 'notion', 'midjourney'
- `limit` (integer, optional): How many tools / items to return (default 10)


### `get_ai_stack_page`

GateOnAI's AI stack pages (/ai-stack-for/...): a step-by-step plan of listed tools for one audience, such as content creators or designers. Without audience you get the list of pages.

**Parameters:**
- `audience` (string, optional): Page slug, e.g. 'content-creators'. Leave out for the list.


### `get_stack_for_role`

My AI Stack: the listed tools and steps that GateOnAI's My AI Stack page shows for one job role (thousands of roles across sectors). Give a job title; if several roles match, you get their slugs to choose from.

**Parameters:**
- `role` (string, required): Job title or role slug, e.g. 'podcast producer', 'nurse', 'data-analyst'
- `limit` (integer, optional): How many tools / items to return (default 10)


### `get_best_for`

Top listed tools by GateOnAI Score for one goal (e.g. writing, images, coding) or for one category. Without arguments you get the goals. Scores are GateOnAI's own method, not an industry standard.

**Parameters:**
- `goal` (string, optional): Goal key or words, e.g. 'writing', 'video'
- `category` (string, optional): Category slug instead of a goal, e.g. 'ai-agents'
- `limit` (integer, optional): How many tools for a category (default 10). A goal always gives its top 3.


### `read_guides`

GateOnAI's guides and weekly notes (the blog): list or search them, or read one by slug - sections, the start of the text, the tools it names and the link to the full text.

**Parameters:**
- `query` (string, optional): Words to search titles, summaries and tags
- `slug` (string, optional): Guide slug to read one guide
- `limit` (integer, optional): How many tools / items to return (default 10)


### `get_community_workflows`

Workflow boards shared on GateOnAI (by GateOnAI or by visitors who chose to share them): title, steps, tools and how often they were copied. No personal data.

**Parameters:**
- `query` (string, optional): Words to filter by title, description or profession
- `limit` (integer, optional): How many tools / items to return (default 10)


## Docker

```bash
docker build -t gateonai-mcp .
docker run -i --rm gateonai-mcp
```

## Transport

This server runs over **stdio** (standard input/output), which is the default for local MCP servers and is supported by all major MCP clients.

For remote/HTTP access:

```bash
python gateonai_mcp_server.py --transport sse --port 8765
```

---

## No API Key Required

GateOnAI's public API is open and does not require authentication. The MCP server connects directly to `https://www.gateonai.com/api`.

---

## About GateOnAI

[GateOnAI](https://www.gateonai.com) is the AI Decision Platform for Business — a directory of thousands of AI tools, sorted by an algorithmic GateOnAI Score, with the GDPR and EU-hosting information each provider publishes and practical AI workflows for professionals.

- 🌐 Platform: [gateonai.com](https://www.gateonai.com)
- 🤖 MCP Docs: [gateonai.com/mcp](https://www.gateonai.com/mcp)
- 🔧 AI Workflow Builder: [gateonai.com/build-my-business-ai-workflow](https://www.gateonai.com/build-my-business-ai-workflow)
- 📁 Browse Tools: [gateonai.com/browse](https://www.gateonai.com/browse)
- 🇪🇺 EU/GDPR Tools: [gateonai.com/eu-ai-tools](https://www.gateonai.com/eu-ai-tools)

---

## License

MIT License — see [LICENSE](LICENSE) for details.
