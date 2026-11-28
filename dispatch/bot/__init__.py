"""The Discord bot's core (ADR-042, step 4d): checks, signing flow and the allowlisted GitHub
client. Nothing here imports ``discord``; the Discord layer is a thin wrapper around
``core.Bot.handle`` (PR 4b). The bot runs as its own Linux user and imports only ``dispatch``,
the standard library, ``httpx`` and ``cryptography`` (a test checks it)."""
