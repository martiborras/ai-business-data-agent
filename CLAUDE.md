# CLAUDE.md

Working agreement for the AI Business Data Agent project.

## Project

A LangGraph agent that answers business questions in natural language over a
PostgreSQL database with fictitious wholesale-distribution data.
Read-only database access is a hard requirement.

## How we work

- Work in small steps. After each step, explain the decisions made.
- Stay strictly within the MVP. No extra features or unnecessary complexity.
- Keep the code minimal and idiomatic.
- Ask before adding any dependency.
- Use English for code, comments and docs.

## Testing

- Write tests before the implementation for safety-critical code.
- A PostgreSQL integration test proving that the read-only role cannot write
  data or change the schema is mandatory.

## Secrets

- Never read, print or ask for the contents of `.env`, `.env.admin` or any API key.
- `.env.example` and `.env.admin.example` hold placeholders only and may be read.

## Database access

- The agent code must only ever use `DATABASE_URL` (the read-only role).
- `ADMIN_DATABASE_URL` may only be used by setup, seeding and test code.
  It must never be imported or referenced by the agent.
- Agent configuration lives in `.env`; `ADMIN_DATABASE_URL` lives only in
  `.env.admin`. The agent loads `.env` only, so its process never receives
  admin credentials.
