# Demo 9 · Dental practice: the practice as an MCP server

**Client:** BrightSmile Dental (fictional private practice).
**Problem:** the practice manager already uses ChatGPT or Claude every day, but those assistants can't see the diary or do anything in it. Building a custom app for every request doesn't scale.

**MCP (Model Context Protocol)** is the open standard AI assistants use to connect to tools. This demo turns the practice into an MCP server, so any MCP client (Claude Desktop, ChatGPT connectors, Cursor, or an n8n agent) can work with the practice's real data, through tools the practice controls.

![MCP server](workflow.png)

## How it's built

**`workflow.json`: the MCP server** (`/mcp/brightsmile-mcp`, MCP Server Trigger, HTTP Streamable transport)
- **Bearer-token auth**: without the token the server returns 403.
- **Server instructions** are sent to every client when it connects: check availability before booking, read the booking back, no clinical advice in messages.
- Seven tools, each backed by the same validated logic as the other demos:

| Tool | Backed by | Guard rail |
|---|---|---|
| `check_availability` | shared availability workflow | real free slots only |
| `book_appointment` | shared booking workflow | validated in code, idempotent |
| `day_schedule` | appointments table | one clinic, one date |
| `find_patient_appointments` | appointments table | exact email match only |
| `practice_faq` | FAQ table | approved answers |
| `recent_email_decisions` | Demo 6 approvals log | read only |
| `message_patient` | send-once outbox | same purpose + patient + day never sent twice |

There is no "run any query" tool. The AI gets the actions the practice decided to allow, nothing more.

**`copilot_workflow.json`: an ops copilot** that proves it works. It's a chat agent whose only tool is n8n's **MCP Client** pointed at the server. It discovers the tools at runtime: add a tool to the server, and the copilot and Claude Desktop can use it with no other changes.

## Tested (real output)

Raw protocol check: `initialize` → server name and instructions; `tools/list` → 7 tools; `tools/call check_availability` → slots. The same request without the token → **403**.

Copilot conversation (the practice manager):
> **Manager:** Is there anything free on Wednesday 2 December after 5pm?
> **Copilot:** Free slots on Wednesday 2 December 2026 after 5:00 PM: 18:00, 18:30
> **Manager:** Book the 18:00 for Jamie Reid, jamie.reid@example.com, hygienist.
> **Copilot:** Booked: Jamie Reid, 2 December 2026 at 18:00 (Hygienist), Ref: BK-0VL3QT2
> **Manager:** What's on the diary for that day now?
> **Copilot:** 17:30 Daniel Moore (New patient check-up) BK-10JYILL · 18:00 Jamie Reid (Hygienist) BK-0VL3QT2
> **Manager:** Email Jamie a short reminder to bring their new patient form.
> **Copilot:** Reminder email sent to Jamie Reid (jamie.reid@example.com).
> **Manager:** Were there any patient complaints this week and how were they handled?
> **Copilot:** Gary Holt (40-minute wait and fee): edited reply by the practice manager offering a £20 credit, a follow-up call and an apology. Gary (unexpected £95 charge): £95 refund, apology, follow-up call on Monday.

The last answer comes from Demo 6's approval log: one MCP server gives the assistant joined-up knowledge of the whole practice.

![Copilot run](run_copilot.png)

## Connect Claude Desktop
Copy [`claude_desktop_config.example.json`](claude_desktop_config.example.json) into Claude Desktop's config, set your n8n URL and the token from the *BrightSmile MCP token* credential, and restart Claude. The seven practice tools then appear in Claude.

## Going live
HTTPS in front of n8n, one token per staff member (or n8n's OAuth option), the diary tools pointed at the practice system's API, and `message_patient` switched to live sending.
