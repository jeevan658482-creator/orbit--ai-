# Model Context Protocol (MCP) Setup (Phase 7)

Orbit includes a permission-controlled JSON-RPC 2.0 MCP client (`app/integrations/mcp_client.py`) supporting `http_jsonrpc` endpoints and approved local `stdio` servers.

## Configuration & Controls

In **Settings -> Memory -> Extensions**:
1. Add an MCP server with a display name, transport (`http_jsonrpc` or `stdio`), endpoint/command, and optional bearer token (stored strictly in Windows Credential Manager via `CredentialStore`).
2. New servers start **disabled and unapproved** (`enabled=False`, `approved=False`). Orbit never installs or launches unknown MCP servers automatically.
3. Click **Approve & Test** to authorize and call `initialize`, `tools/list`, and `resources/list`.

## Security Boundaries

- Remote HTTP MCP endpoints require both `Capability.EXTERNAL_INTEGRATIONS` and `Capability.NETWORK_REQUEST`; local loopback/stdio MCP calls require `Capability.EXTERNAL_INTEGRATIONS`.
- All discovered MCP tool descriptions, resource names, and tool call results are tagged `UntrustedContent(TrustSource.PLUGIN_OUTPUT)` and never override Orbit's permission policy or user intent.
- Arguments pass through `PromptInjectionGuard` and `ToolRegistry` validation before execution.
