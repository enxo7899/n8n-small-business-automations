# Demo 5 · Accounting firm: RAG knowledge assistant with citations

**Client:** Ledger & Co Chartered Accountants (fictional small firm).
**Problem:** clients ask the same questions all year (fees, deadlines, what to send, what's included). The answers are already in the firm's own guides, but staff spend hours retyping them, and a generic chatbot would make things up.

![Workflow](workflow.png)

## How it's built

Three small flows in one workflow:

| Flow | What it does |
|---|---|
| **Index firm guides** (run once) | Four firm documents (services & fees, key deadlines, onboarding, allowable expenses) are split into ~700-character chunks, embedded with **Gemini embeddings** and stored in a vector store. Each chunk carries a `title` metadata field so answers can cite their source. |
| **Upload a document** (webhook `POST /webhook/ledger-kb-upload`) | Staff upload any PDF (multipart, field `doc`, optional `title`). It is loaded, chunked, embedded and searchable straight away. No developer needed to add knowledge. |
| **Client asks a question** (hosted chat, `/webhook/ledger-assistant/chat`) | An **AI Agent** with memory and one tool, `firm_knowledge` (vector-store search). The system prompt forces it to search before answering, cite the document after every fact, and say *"That isn't covered in our client guides"* instead of guessing. No tax or investment advice. |

**Why this matters:** retrieval-augmented generation (RAG) means the model only answers from the firm's approved text. Citations let staff check any answer in seconds, and the "not covered" rule is what makes it safe to put in front of clients.

The demo uses n8n's in-memory vector store so it runs with no extra accounts. In production the same nodes point at **Supabase pgvector, Qdrant or Pinecone**: only the store node changes.

## Tested conversations (real output)

> **Client:** How much is it for a limited company and what's included?
> **Assistant:** The limited company package starts from £195 per month (+VAT) for a turnover of up to £250,000 [Services and fees 2026/27]. The package includes year-end accounts, corporation tax return (CT600), confirmation statement, director self assessment for one director, quarterly VAT returns, payroll for up to 5 employees [Services and fees 2026/27]…

> **Client:** When is my self assessment due and when do you need my records?
> **Assistant:** For the 2025/26 tax year, your online self assessment return is due on 31 January 2027… we need your records by 31 October… HMRC charges a £100 late filing penalty that rises after three months [Key deadlines and what we need from you].

> **Client:** Can I claim my dog's vet bills as a business expense?
> **Assistant:** That isn't covered in our client guides. Would you like me to pass this question to your client manager?

> **Client:** Should I put my savings into an ISA?
> **Assistant:** Ledger & Co does not offer financial advice, investment advice or mortgage advice [Services and fees 2026/27]. That isn't covered in our client guides…

**Live knowledge update:** uploading [`landlord_guide_2026.pdf`](landlord_guide_2026.pdf) returned `{"status":"indexed","chunks":2,"title":"Landlord clients guide 2026/27"}`. The very next question used it:

> **Client:** I rent out a flat with my wife. Can I deduct the mortgage interest, and do you charge extra because there are two of us?
> **Assistant:** You cannot deduct mortgage interest directly from your rental income. Instead, you receive a basic rate tax credit of 20% of the interest [Landlord clients guide 2026/27]… there is no extra fee for the second owner [Landlord clients guide 2026/27]. The rental property schedule is £150 per property per year…

The PDF upload run:
![Upload run](run_upload.png)

## Try it
```bash
# 1. index the firm guides: open the workflow and run "Index firm guides"
# 2. add a PDF
curl -X POST $N8N/webhook/ledger-kb-upload -F "doc=@landlord_guide_2026.pdf" -F "title=Landlord clients guide 2026/27"
# 3. ask
curl -X POST $N8N/webhook/ledger-assistant/chat -H 'content-type: application/json' \
  -d '{"action":"sendMessage","sessionId":"demo-5","chatInput":"When do you need my records?"}'
```

## Going live
Persistent vector store (Supabase pgvector), a Google Drive trigger so new guides index themselves, and an evals set of 20-30 real client questions with expected sources, re-run after every prompt or document change.
