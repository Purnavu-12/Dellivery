# Dellivery engineering

Read this file, local overrides if present, USER.md, IDENTITY.md and local task memory before changing the project. Review the relevant design notes.

- Keep customer decisions in deterministic workflow code. A model may extract intent and structured non-sensitive values.
- Store TMS write intent before calling the TMS. Reuse the operation key across retries and reconcile before claiming success.
- Keep live WhatsApp, sandbox and evaluation routing isolated. The database controls live dispatch and starts paused.
- Never stage local instructions, raw pilot data, credentials, PII, or private memory. Review staged files, run relevant tests and check for secrets before conventional commits.
- Run `uv sync`, `uv run pytest` and `npm ci --prefix apps/web`. Run the stack with `docker compose up --build`.
- For a major change, record the design, validation and risks. Update architecture, commands and local task state.
