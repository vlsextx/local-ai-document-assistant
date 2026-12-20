# Threat model

Scope: the core, `llama-server` and the desktop app (QA-8, QA-9, [ADR-0005](../adr/0005-authentication.md), [ADR-0006](../adr/0006-frontend.md), [ADR-0008](../adr/0008-model-layer-and-agent-loop.md)). Physical access to an unlocked computer is out of scope: the operating system's lock screen covers it.

## Trust boundaries

- **Untrusted input:** document content, including front matter and file names; everything the model outputs; requests of remote clients in Host mode.
- **Private data:** documents, the index, sessions, keys of the core; all on machines the user controls.
- **Output channels:** the GUI (webview with IPC), MCP clients, authenticated remote clients on the LAN. No channel to the internet.

## Main threats (OWASP Top 10 for LLM Applications 2025)

| Threat | How it applies here | Mitigation |
|---|---|---|
| LLM01 Prompt injection (indirect) | A document contains instructions for the model | Agent tools only read; answers only from the sources, with citations (ADR-0008); authorization is checked in code, never left to the prompt. Planned with the agent loop: fragments in tool results wrapped in delimiters that a document cannot close, measured in the eval set |
| LLM05 Improper output handling | Model output with HTML or script reaches the webview, where script can call IPC | Sanitized rendering, strict CSP, no `bypassSecurityTrust*` (ADR-0006; enforced by ESLint) |
| LLM02 Sensitive information disclosure | Another user's sessions in Host mode; secrets in document folders reach the index and the model | A user identity on every request (FR-12, ADR-0005); the file sandbox refuses paths outside a location and secret files ([spec](../specs/file-sandbox.md)) |
| LLM10 Unbounded consumption | An agent loop or a generation that never ends; a hostile file that exhausts the parser | Step limit and `max_tokens` (ADR-0008); resource limits for parsing (QA-9) |

## Lethal trifecta

Private data and untrusted content are the same documents, so these two legs cannot be separated. The design breaks the third leg, **external communication**: the agent has no tool that sends data or opens a URL; the core makes no outbound internet calls (QA-8); `llama-server` listens on `127.0.0.1`; the webview's CSP allows no remote sources (`img-src 'self' data:`, `connect-src` IPC only), so an injected Markdown image cannot leak data. Accepted residual risk: the user may open a link that the model wrote.
