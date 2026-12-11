# AETHER

**One identity. Many minds. Shared memory.**

AETHER is a personal AI platform that gives you one assistant across many
models. Most AI tools treat each provider as a separate assistant with its own
context. AETHER puts three things in front of all of them instead: a single
identity, memory that you control, and a model router. It answers from a local
model on your own GPU or from Claude in the cloud. It picks the model by
privacy level, availability and free GPU memory.

> **Status:** early stage, built by one person for a single user on their own
> machine (Arch / GNOME, 8 GB GPU). Phases 0–2 are done and Phase 3 (web UI,
> phone access, tools) is in progress. It is not production-ready.

## Contents

- [What works today](#what-works-today)
- [How a request flows](#how-a-request-flows)
- [Privacy levels](#privacy-levels)
- [Roadmap](#roadmap)
- [Quick start](#quick-start)
- [Repository layout](#repository-layout)
- [Documentation](#documentation)
- [How it is built](#how-it-is-built)
- [License](#license)

## What works today

| Area | What it does |
|---|---|
| **Core API** | FastAPI service with bearer-token auth, `/chat`, `/health`, `/ready` (status of each component) and a structured error format. |
| **Model routing (Nexus)** | Routes each request to a local model (llama-swap, with Ollama as an optional fallback) or to Claude. It decides by privacy level, provider health and free VRAM, and fails over between providers. A cap on cloud output tokens keeps costs bounded. |
| **One identity** | Every model call goes through one function that applies the single AETHER identity (`identity/aether.yaml`), so every model answers as the same assistant. |
| **Shared memory** | A memory store with an owner API (`/memory`: list, search, create, approve, correct, delete, export). Approved memory goes into model calls within each provider's privacy limit. |
| **Memory proposals** | Models can suggest facts worth remembering. Suggestions wait as *pending* and are never used until you approve them. |
| **Safety rails** | A secret-shaped-text check blocks cloud sends. Logs redact secrets and never contain prompt or answer text. Local hosts must be trusted before they get private data. The event log is append-only. |
| **Data at rest** | One Postgres database on an encrypted LUKS2 volume, with verified daily and weekly backups and a restore runbook. |
| **Dispatcher (dev tooling)** | A prototype that sorts GitHub issues to either a local coding model or Claude Code, writes briefs and opens PRs that the owner reviews. See [`dispatch/README.md`](dispatch/README.md). |

## How a request flows

```mermaid
flowchart LR
    U[You<br/>curl / web UI / phone] -->|Bearer token| C[Core<br/>FastAPI]
    C --> M[(Memory<br/>Postgres, encrypted)]
    C --> N{Nexus router<br/>privacy · health · VRAM}
    N -->|Public / Personal / Sensitive| L[Local model<br/>llama-swap · Ollama]
    N -->|Public / Personal,<br/>allow_cloud only| CL[Claude]
    N -.->|Secret| X[Refused:<br/>never sent]
    C --> E[(Append-only<br/>event log)]
```

## Privacy levels

The caller sets each request's level. A request with no level is treated as
**Personal**. AETHER does not classify content itself yet.

| Level | Local model (trusted host) | Cloud (Claude) |
|---|---|---|
| **Public** | ✅ | ✅ when `allow_cloud: true` |
| **Personal** (default) | ✅ | ✅ when `allow_cloud: true` |
| **Sensitive** | ✅ | ❌ |
| **Secret** | ❌ | ❌ |

Cloud is opt-in for each request. An untrusted local host is treated like the
cloud (ADR-032). Memory follows the same limits, and Sensitive memory is only
added when a request sets `include_sensitive: true`. The full rules are in
[`docs/05_Security_and_Permissions.md`](docs/05_Security_and_Permissions.md).

## Roadmap

| Phase | Scope | Status |
|---|---|---|
| 0 | Repository foundation, Sentinel CI | ✅ Done (2026-11-14) |
| 1 | Core + Nexus: one identity, two models | ✅ Done (2026-11-14) |
| 2 | Memory | ✅ Done (2026-11-27) |
| 3 | Web UI, phone access over Tailscale, tools with permission levels, n8n jobs | 🚧 In progress |
| Future | 3D memory graph, native Android app and more, once v1 is in daily use | Later |

Details and exit criteria are in
[`docs/04_Development_Roadmap.md`](docs/04_Development_Roadmap.md).

## Quick start

You need [uv](https://docs.astral.sh/uv/) and Docker. The commands are for
fish.

```fish
sudo pacman -S uv
git clone https://github.com/BoxDelta/aether
cd aether
uv sync
uv run pre-commit install          # local guardrails (gitleaks, ruff, …)

cp .env.example .env
echo "AETHER_API_TOKEN="(openssl rand -hex 32) >> .env

uv run uvicorn core.app:create_app --factory --reload
curl -s http://127.0.0.1:8000/health
```

To get chat with memory working, you also need the database (Postgres, roles
and migrations), at least one model (llama-swap, Ollama or a Claude key) and
the encrypted volume. All of it is covered step by step in
**[`docs/SETUP.md`](docs/SETUP.md)**.

Run the same checks as CI:

```fish
uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest
```

## Repository layout

```
core/        Core API: app factory, auth, /chat, /ready, /memory, DB, events, backups
router/      Nexus: provider contract, routing rules, llama-swap / Ollama / Claude adapters
memory/      Memory store, retrieval limits, proposals, post-restore repair
identity/    The single AETHER identity (aether.yaml)
web/         Web UI (React + TypeScript + Tailwind, built to static files)
dispatch/    Dispatcher prototype (dev tooling, not part of the runtime)
migrations/  Alembic migrations
scripts/     safemerge backup copy, systemd units, helper scripts
docs/        Charter, architecture, roadmap, security, ADRs, runbooks
tests/       pytest suite (DB tests marked `db`)
```

## Documentation

| Start here | |
|---|---|
| [`docs/SETUP.md`](docs/SETUP.md) | Full setup: checks, merge gate, Core, local models, Postgres, backups |
| [`docs/README.md`](docs/README.md) | Map of every design document |
| [`docs/CODE_TOUR.md`](docs/CODE_TOUR.md) | One-page tour of the code |
| [`docs/QUICK_REF.md`](docs/QUICK_REF.md) | Entry points, key modules, commands |
| [`docs/adr/`](docs/adr/) | Architecture decision records (the *why*) |
| [`docs/runbooks/`](docs/runbooks/) | Step-by-step checks on the real machine |
| [`CONTRIBUTING.md`](CONTRIBUTING.md) · [`SECURITY.md`](SECURITY.md) | How to contribute and report issues |
| [`CLAUDE.md`](CLAUDE.md) | Rules for AI coding assistants working on this repo |

## How it is built

- **Stack:** Python + FastAPI, PostgreSQL, Alembic, uv, React + Vite + Tailwind
  for the UI. Local inference runs through llama-swap or Ollama. Cloud
  inference uses Claude.
- **Checks:** ruff, mypy (strict) and pytest with live DB tests run in
  **Sentinel** (GitHub Actions) on every push and pull request. Local
  pre-commit hooks add gitleaks.
- **Process:** one branch and one PR for each issue. Every major decision is
  recorded as an ADR. Merges go through the owner's `safemerge` gate (see
  [`docs/SETUP.md`](docs/SETUP.md#merging-with-safemerge-backup-copy-in-scripts)).

## License

Apache-2.0. See [`LICENSE`](LICENSE) and [`NOTICE`](NOTICE). The AETHER name is
not licensed.
