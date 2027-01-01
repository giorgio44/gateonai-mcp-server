# Changelog

## 2.3.1 - 2027-01-01 (the hosted server at gateonai.com runs this code)

Tool names and arguments are unchanged.

### Fixed
- `shortlist_tools`: with a filter (EU hosting stated, GDPR referred to, MCP server) the search looks only among the tools
  that pass it. Before, the filter ran after the search and some tasks gave an empty list although listed tools existed.
- Quoted provider sentences end at a whole word.
- Links to category pages, My AI Stack and community boards use the current addresses.
- Workflow plans wait for each other when several are asked at once, and name the steps for which no listed tool fits.
- `get_best_for`: the `limit` text says that a goal always gives its top 3.

### Changed
- One more try, a second later, after "too many requests" or a short outage.
- Errors say in plain words what went wrong and what to try next.
- `get_ai_workflow` and `build_workflow_board` state that the goal text may be sent to an AI model provider (Groq) to plan
  the steps, and may be kept with its result for up to 6 hours.
- Server instructions begin with "what AI companies say about their tools, with the source and the date".
- README: one question to try first.

## 2.3.0 - 2026-12-18

### Added
- `shortlist_tools`: a short list of AI tools for one task, with the reason each tool is on it and its sources.
  Optional filters: EU hosting stated, GDPR referred to on provider pages, official MCP server, pricing model.
- MCP App: resource `ui://gateonai/shortlist.html` (`text/html;profile=mcp-app`), linked from `shortlist_tools`
  through `_meta.ui.resourceUri`. Provider text is inserted as text only.
- Optional `provenance` (url, type, label, checked_at) in the output schema. `get_tool_details` ends with a
  "Sources" section listing the provider pages GateOnAI used.

### Changed
- Server instructions describe GateOnAI as "a European directory".
- Internal 2.2.0 (provenance + shortlist_tools) was not released on its own; it is part of 2.3.0.

## 2.1.1.post2 - 2026-12-03

- README: ownership line for the official MCP Registry (`mcp-name: io.github.giorgio44/gateonai-mcp`), so the registry entry can list
  this PyPI package next to the hosted endpoint. No code change.

## 2.1.1.post1 - 2026-12-03

### Changed
- README only: the connection graph is described without a fixed size (the live count is in the badge). No code change.

## 2.1.1 - 2026-12-03 (the hosted server at gateonai.com runs this code)

### Changed
- Plainer wording in the tool and prompt descriptions (no promotional words). Tool names, inputs and outputs are unchanged.
- README: install from PyPI (`pip install gateonai-mcp-server`, `uvx --from gateonai-mcp-server gateonai-mcp`) or use the hosted endpoint `https://www.gateonai.com/mcp/`; live counts are no longer written as fixed numbers.
- Publishing workflow uses GitHub Actions versions that run on Node.js 24.

## 2.1.0 - 2026-12-02 (the hosted server at gateonai.com runs this code)

### Changed
- Built on the MCP Python SDK 2.x (`mcp>=2.3`): one server for protocol 2026-07-28 and the 2025 versions.
- 25 tools. New read-only tools, one per site service: `browse_categories`, `find_tools_for_task`, `get_alternatives`, `get_ai_stack_page`, `get_stack_for_role`, `get_best_for`, `read_guides`, `get_community_workflows`.
- `get_tool_details` adds the section "Check the provider's own documents": links to the provider's own privacy policy, legal notice / imprint and terms (found automatically, checked monthly), four generic questions to ask the provider, and the note that GateOnAI does not review these documents.
- The "## Tools" table and the "## Tool Reference" in this README are generated from the server's own tool list.
- Every tool keeps the same `outputSchema` and returns `structuredContent`.

## Unreleased - 2026-11-01 (same tools and arguments; the hosted server at gateonai.com runs this code)

### Changed
- `analyze_ai_stack` keeps its earlier output (tools not listed, category overlaps, graph connections) and adds a
  "My AI Stack DNA" part - the same data as the page https://www.gateonai.com/my-ai-stack (API `/api/my-stack/`):
  what the stack can make together by input/output type, tools with identical inputs and outputs, output types none
  of the tools gives with the highest-scored tools that take something the stack already has (no paid placement),
  facts (EU hosting stated by the provider, listed MCP server, tools not tagged yet, data date) and a link to the
  animated page. The first tools up to the page's limit are used for this part.
- Wording: a connection means one tool gives out a type of content the other takes in (GateOnAI input/output tags) -
  a possible hand-over, not a confirmed integration between the products.

## Unreleased - 2026-10-30 (same tools as 1.4.2 plus one optional argument; the hosted server at gateonai.com runs this code)

### Changed
- `get_trending_tools`: the description states the real rule (at least 3 clicks to the tool's own website from GateOnAI
  visitors in the last 7 days, bots not counted). When no tool meets it, the answer says so and suggests `whats_new` or
  `search_ai_tools`; no other ranking is shown in its place. (It used to say "based on real user engagement data" and
  returned only a title when the list was empty.)
- `get_eu_gdpr_tools`: every result quotes the provider's own sentence, links the source page and gives the date of the
  automatic check; alphabetical, no score ranking. New optional argument `query` (words in the name or tagline).
- Usage counters (hosted server only, when Redis is enabled): only the server's own tool names are counted; any other
  name (for example registry probes) goes to one `_invalid` counter; calls from GateOnAI's own check scripts are not
  counted. Counters stay non-personal (tool name, day, short client label; never an IP).

## Unreleased - 2026-10-16 (same tools and arguments as 1.4.2; the hosted server at gateonai.com runs this code)

### Changed
- No numbers are written in the code any more. Every figure in the tool descriptions and in `get_site_stats` is read
  live from the GateOnAI API; if a call fails, the last value read is shown with its date ("2,870 (as of
  2026-10-16)"); a figure never read since the server started is left out.
- Wording: "listed" instead of "verified" AI tools; GDPR/EU filters describe what they are (provider pages that refer
  to the GDPR, providers that state EU hosting); compatibility and pipeline tools say the connections are computed
  from automatically assigned input/output tags and are not tested; "suggest a tool sequence" instead of "optimal".
- The disclaimer appended to every result says "independent, algorithmic assessment".

## 1.4.2 - 2026-10-05

- Three ready-made prompts, shown by clients as one-click commands: `find_ai_tool` (task, budget), `build_ai_workflow` (goal, profession) and `compare_tools` (tools)
- The server now advertises the prompts capability

## 1.4.1 - 2026-10-03

### Changed
- Compliance tool descriptions now say what the information is: what each provider publishes about GDPR compliance
  and EU hosting (previously described as "manually verified by GateOnAI").
- `gdpr_only` describes the filter precisely: tools whose providers state GDPR compliance.

## 1.4.0 - 2026-10-03

### Changed
- `build_workflow_board` no longer stores anything on GateOnAI's servers. It returns a share link that contains the
  board itself (after the `#`, which browsers never send to any server). The user can open it, clone it into their own
  Workbench and share it. Each step carries a short note, e.g. "Step 1: Transcribe audio".
- `build_workflow_board` is now annotated `readOnlyHint: true`.

### Notes
- Boards created through earlier versions stay available until 30 days after they were created, then are deleted
  automatically.

## 1.3.2 - 2026-09-30

### Fixed
- `compare_ai_tools`: the optional `tool3_slug` was declared outside the input schema's `properties`, so AI clients could not see the 3-way comparison option.

## 1.3.1 - 2026-09-30

### Fixed
- 11 example values in tool parameter descriptions did not exist in GateOnAI (e.g. `gemini` instead of `google-gemini`, category `writing` instead of `writing-assistant`), so AI clients copying them got errors. All 53 examples are now verified against live data.

## 1.3.0 - 2026-09-29

### Added
- `compare_ai_tools` accepts an optional `tool3_slug` for 3-way comparisons (same data as gateonai.com/compare/a/b/c).
- `get_workflow_template` resolves free-text professions to one of 2,800+ templates (e.g. "marketer" -> "Email Marketer"), with a helpful message when nothing matches.

### Fixed
- `search_ai_tools` could time out: it now skips the site's AI-written explanations (faster, and AI clients explain results themselves). The first search after a server restart is also much faster.

## 1.2.0 - 2026-09-28

### Added
- Structured output on all 17 tools: every tool declares an `outputSchema` and returns `structuredContent` with `tool`, `markdown`, `links` and `is_error` (the text content is unchanged for older clients).
- `Dockerfile` (runs the stdio server; no API key, Redis or configuration needed) and `glama.json`.

### Fixed
- `get_prompts_for_profession` called an API route that no longer existed.
- Failures are now flagged with `isError`, with a readable message (timeouts used to return an empty error).
- Workflow tools (`get_ai_workflow`, `build_workflow_board`) wait up to 45 s for goal planning on new requests.

## 1.1.1 - 2026-09-27

### Changed
- `analyze_ai_stack` and `get_market_landscape` no longer report pricing breakdowns. As a precaution, analyses and notifications never make claims about third-party pricing; tool listings still show the catalog's pricing label only.

## 1.1.0 - 2026-09-26

### Added
- `build_workflow_board`: turns a goal described in plain language into a shareable GateOnAI Workbench board (public link to open, share or clone). Boards created through MCP are never indexed by search engines.
- `analyze_ai_stack`: automated, observation-only notes about a set of tools (category overlaps, data connections in the IO-compatibility graph, pricing-model mix), with a disclaimer.
- Seven more tools that were already live on the hosted server: `get_compatible_tools`, `find_ai_pipeline`, `whats_new`, `find_similar_by_philosophy`, `get_market_landscape`, `match_prompt_to_task`, `get_workflow_template`.

### Changed
- Workflows now come from the user's goal (steps planned from the request), not from a fixed per-profession template.
- The server now runs without Redis: usage stats and resource subscriptions are enabled only on the hosted gateonai.com service.
- Dependency pinned to `mcp>=1.28,<2`: mcp 2.x changed the server API.

### Fixed
- Resource URIs are plain strings (required by newer mcp releases).
