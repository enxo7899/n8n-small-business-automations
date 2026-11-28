# Shared building blocks

Import these before the demos. Every demo calls them, so the rules live in one place.

| Workflow | Purpose |
|---|---|
| [00_setup.json](00_setup.json) | Run once: creates the data tables (skips existing) and seeds the dental FAQ, some past appointments and the vet client accounts used by Demo 7. |
| [01_error_handler.json](01_error_handler.json) | Set as **Settings → Error workflow** on every workflow. Logs to `sb_error_log` (workflow, node, message, execution link) and alerts on-call once per failed execution. |
| [02_send_message_once.json](02_send_message_once.json) | The only way anything is sent. Keyed outbox: a repeated key is skipped. `live_send=false` writes to `sb_outbox` instead of emailing. |
| [03_check_availability.json](03_check_availability.json) | Free 30-min slots for a clinic + date (opening hours per clinic, past slots removed). |
| [04_book_appointment.json](04_book_appointment.json) | Idempotent, validated booking. Same key returns the existing booking. Rejects closed days, off-grid times, past times, taken slots and bad emails, and returns the nearest free alternatives. |

![Book appointment](screenshots/book_appointment.png)

**Error handler catching real failures.** During testing the free Gemini tier hit its daily limit. Each failure was retried 3 times, then landed here, was logged with a link to the execution, and raised one alert:
![Error handler run](screenshots/error_handler_run.png)

**Send-once skipping a repeat:**
![Duplicate skipped](screenshots/send_once_duplicate_skipped.png)

### A note on concurrency
Data tables have no unique constraints, so "check then insert" can race if two identical requests arrive in the same instant. For a client build with real volume, put bookings/outbox in Postgres with a unique index on the key (`INSERT … ON CONFLICT DO NOTHING`) or set the webhook workflow to process one execution at a time. The workflow logic stays the same.
