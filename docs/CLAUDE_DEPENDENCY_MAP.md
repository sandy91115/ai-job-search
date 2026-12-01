# Claude dependency map

| Existing surface | Runtime dependency | OpenAI migration treatment |
|---|---|---|
| `CLAUDE.md`, numbered methodology files | Automatically discovered by Claude | Read through canonical workspace pointers; preserve candidate facts and methodology |
| `.claude/commands/*.md`, `$ARGUMENTS` | Slash-command parsing and guided conversation | Typed CLI arguments plus resumable Python workflows |
| `.claude/skills/*/SKILL.md` | Skill triggering and turn-scoped tool grants | Read relevant canonical content; expose only explicit application tools |
| `posting-fetcher` agent | Claude subagent/tool runtime | Restricted retrieval service; preserve posting integrity checks |
| `posting-scorer` agent | Claude scoring/research execution | Typed OpenAI evaluation with deterministic final scoring |
| `application-reviewer` agent | Claude research and critique | Typed OpenAI review; Python applies approved revisions |
| `Read`, `Glob`, `Grep`, `Write`, `Edit` | Claude filesystem tools | Narrow Python functions with explicit paths; no arbitrary model shell |
| `WebFetch`, `WebSearch` | Host-provided network tools | Retrieval adapter and explicitly configured search capability |
| `AskUserQuestion` | Interactive runtime approval | CLI prompts and persisted proposed changes; no writes before approval |
| `.claude/settings.json` | Claude-specific allow/ask/deny behavior | Preserve for existing usage; implement independent Python permissions and approval checks |
| Gmail `mcp__claude_ai_Gmail__*` | Claude connector and session credentials | Standalone authorized Gmail API client, later phase |
| Notion MCP tools | Connected Notion workspace | Standalone Notion integration, later phase |
| Scrape WebSearch fallback | Host search tool | Must be explicitly configured and tested; no invented search results |
| Community portal CLI skills | Bun plus adapter-specific contract | Bridge reviewed adapters with fixed argv; no blind Markdown command execution |

The Agents SDK does not automatically reproduce Claude Code's tools, permissions,
filesystem access, connectors or slash commands. Those contracts must be implemented
and tested in the application. Profile facts which truthfully mention Claude Code
must not be rewritten as OpenAI experience merely because the runtime changes.

Reusable code: identity/dedup helpers, deterministic score/state logic, salary
utilities, HTTP/posting checks, report renderer and PDF checks. Storage path adapters
and typed boundaries may require minor changes as workflows migrate. CLI orchestration,
interactive approvals and integrations require new executable implementations.
