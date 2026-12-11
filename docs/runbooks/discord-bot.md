# The Discord bot: setup, live test, updating and revoking (ADR-042, step 4d)

This runbook sets up the bot that turns a `/task` you type in `#aether-dispatch` into a signed
GitHub issue the dispatcher picks up. **You do every step yourself.** Nothing in the repo
creates the user, the keys, the Discord application or the tokens for you, and **no token ever
goes into a chat**: tokens are pasted only at a hidden prompt (`read -s`) in a terminal on this PC.

-   The design and its limits are in ADR-042. Read its **Limits** first: the bot's separate Linux
    user is a real boundary only while your user is not root-equivalent, and your user is in the
    `docker` group (an accepted risk while the bot has only the `claude` route; #230 fixes it and
    must be done before any Discord local route).
-   **Whatever you type in `/task` becomes a public GitHub issue**, readable and copyable by anyone,
    kept in history. No personal details, no secrets, no memory data (docs/05 §10.4).
-   Commands are fish. Lines marked `# expect:` say what you should see; anything else, stop and
    use "If something fails" at the end.
-   Nothing here is automatic. The bot does not start until you do step 5.

## What you need to do by hand (the whole list, in order)

1.  Discord, in a browser: turn on Developer Mode and copy three IDs; create the application;
    turn "Public Bot" off; keep the bot token page open; invite the bot to your private server.
2.  GitHub, in a browser logged in as `boxdelta-dispatch`: create the second classic token
    (`public_repo`, 90 days); keep the page open.
3.  A **text console** (Ctrl+Alt+F3): the `sudo` steps that create the Linux user, the key, the
    files and put the tokens in them.
4.  Still on the console: deploy the code and the unit, check the resolver, start the bot.
5.  Back on the desktop: the live test, then close the test issue.
6.  Later: update, rotate and revoke.

## 0. Before you start

-   Your Discord account has two-factor authentication on. The bot's trust rests on Discord's
    user ID: a takeover of your Discord account defeats it (ADR-042 Limits).
-   You have a **private** Discord server with only you in it, and a channel `#aether-dispatch`.
-   The merged `main` contains this runbook, `dispatch/bot/`, `discord-py` in `uv.lock` and
    `scripts/systemd/system/aether-bot.service`. (It does once the pull request that adds this
    file is merged.)
-   Services on this PC listen on `127.0.0.1` only. Check from any terminal:

    ```fish
    /usr/bin/ss -ltn | /usr/bin/grep -E '(0\.0\.0\.0|\[::\]|\*):'
    # expect: nothing you did not intend to expose. Fix any hit first (ADR-042 appendix:
    # the bot can reach this PC's own public addresses).
    ```

## 1. Discord (browser, normal desktop)

**1a. Developer Mode and your IDs.** These three numbers are not secret, but they are private;
you type them into the terminal in step 3, not into a chat.

-   Discord → User Settings → Advanced → turn on **Developer Mode**.
-   Right-click **your own name** (in the member list) → **Copy User ID**. This is
    `BOT_OWNER_DISCORD_ID`.
-   Right-click the **server icon** → **Copy Server ID**. This is `BOT_GUILD_ID`.
-   Right-click the channel **`#aether-dispatch`** → **Copy Channel ID**. This is `BOT_CHANNEL_ID`.
-   Write the three numbers on paper. Each is 17 to 19 digits.

**1b. Create the application.**

-   Open <https://discord.com/developers/applications> → **New Application**, name it
    `Aether Dispatch`, accept the terms.
-   **Installation** page: under Installation Contexts, tick **Guild Install only** (no User
    Install). Set **Install Link** to **None**, so nobody gets a link that adds the bot.
-   **Bot** page:
    -   **Public Bot: off.** (Nobody else can invite it.)
    -   **Privileged Gateway Intents: all three off** (Presence, Server Members, Message Content).
        The bot reads only slash commands and needs none of them.
    -   Require OAuth2 Code Grant: off.

**1c. The bot token.**

-   Bot page → **Reset Token** → confirm → the token is shown **once**. Do not copy it into any
    file, note or chat. **Keep this browser tab open** until step 3c, where you paste it into a
    hidden prompt. If you lose it, press Reset Token again (the old one stops working).

**1d. Invite the bot to your private server.**

-   **OAuth2** page → **URL Generator**: scopes **`bot`** and **`applications.commands`**; under
    Bot Permissions tick **nothing**; Integration Type **Guild Install**.
-   Open the generated URL, pick your private server, **Authorise**.
-   Check: the bot appears in the member list, offline. (It stays offline until step 4.)

## 2. GitHub: the bot's own token (browser logged in as `boxdelta-dispatch`)

Use a separate browser profile or a private window, signed in as the machine user
`boxdelta-dispatch`, not as yourself.

-   Settings → Developer settings → Personal access tokens → **Tokens (classic)** →
    **Generate new token (classic)**.
-   Note: `aether-bot`. Expiration: **90 days**. Scopes: **only `public_repo`**. Generate.
-   The token (`ghp_...`) is shown once. **Keep the tab open** until step 3c.
-   This is a second token, separate from the dispatcher's, so each can be revoked alone. Put the
    expiry date in your calendar; rotate it a week before (section 6).

## 3. The text console (sudo steps)

Why a text console: a `sudo` function or a `PATH` entry written into your normal shell or
desktop session could capture your password or run a fake tool. A console login starts clean.
(Docker group, polkit and shell-configuration limits: ADR-042 Limits.)

-   Press **Ctrl+Alt+F3**, log in as yourself, then start a clean shell:

    ```fish
    /usr/bin/fish --no-config
    ```

-   Every command below uses `/usr/bin/sudo` and absolute paths on purpose. Replace the capital
    placeholders with your numbers from step 1a. Do **not** type a token on any of these lines.

**3a. The user and the folders.**

```fish
/usr/bin/sudo /usr/bin/useradd --system --user-group --no-create-home --home-dir /nonexistent --shell /usr/bin/nologin aether-bot
/usr/bin/sudo /usr/bin/install -d -o aether-bot -g aether-bot -m 700 /etc/aether-bot /var/lib/aether-bot
/usr/bin/sudo /usr/bin/install -d -o root -g root -m 755 /etc/aether-dispatch /opt/aether-bot
```

**3b. The signing key, the public key and your ID.**

```fish
/usr/bin/sudo -u aether-bot /usr/bin/sh -c 'umask 077; /usr/bin/openssl genpkey -algorithm ed25519 -out /etc/aether-bot/proof.key'
/usr/bin/sudo -u aether-bot /usr/bin/openssl pkey -in /etc/aether-bot/proof.key -pubout | /usr/bin/sudo /usr/bin/tee /etc/aether-dispatch/proof.pub >/dev/null
/usr/bin/sudo /usr/bin/chown root:root /etc/aether-dispatch/proof.pub
/usr/bin/sudo /usr/bin/chmod 644 /etc/aether-dispatch/proof.pub
printf '%s\n' YOUR_USER_ID | /usr/bin/sudo /usr/bin/tee /etc/aether-dispatch/owner_id >/dev/null
/usr/bin/sudo /usr/bin/chown root:root /etc/aether-dispatch/owner_id
/usr/bin/sudo /usr/bin/chmod 644 /etc/aether-dispatch/owner_id
```

The private key never leaves `/etc/aether-bot/` (readable by `aether-bot` only). The public key and
your ID go in root-owned files the dispatcher and `verify` read; nothing running as you can change them.

**3c. The bot's settings file: IDs, then the two tokens at hidden prompts.**

```fish
/usr/bin/sudo /usr/bin/install -o aether-bot -g aether-bot -m 600 /dev/null /etc/aether-bot/bot.env
printf 'BOT_OWNER_DISCORD_ID=%s\nBOT_GUILD_ID=%s\nBOT_CHANNEL_ID=%s\n' YOUR_USER_ID SERVER_ID CHANNEL_ID | /usr/bin/sudo -u aether-bot /usr/bin/tee -a /etc/aether-bot/bot.env >/dev/null
read -s -P 'Discord bot token (from the Discord tab): ' tok; and printf 'DISCORD_BOT_TOKEN=%s\n' $tok | /usr/bin/sudo -u aether-bot /usr/bin/tee -a /etc/aether-bot/bot.env >/dev/null; set -e tok
read -s -P 'GitHub token for aether-bot (from the GitHub tab): ' tok; and printf 'BOT_GITHUB_TOKEN=%s\n' $tok | /usr/bin/sudo -u aether-bot /usr/bin/tee -a /etc/aether-bot/bot.env >/dev/null; set -e tok
```

You paste each token at the hidden prompt: nothing is shown, echoed, kept in history or put on a
command line. Then close both browser tabs.

**3d. Checks (each must behave as noted).**

```fish
/usr/bin/cat /etc/aether-bot/proof.key            # expect: Permission denied
/usr/bin/cat /etc/aether-bot/bot.env              # expect: Permission denied
/usr/bin/sudo -u aether-bot /usr/bin/cat /home/$USER/.config/aether-dispatch/dispatch.env   # expect: Permission denied
/usr/bin/sudo -k; /usr/bin/sudo -n /usr/bin/true; echo $status   # expect: non-zero (sudo asks for a password)
/usr/bin/sudo -l | /usr/bin/grep -i nopasswd      # expect: no output
/usr/bin/ls -l /etc/aether-dispatch               # expect: both files root:root, -rw-r--r--
/usr/bin/sudo /usr/bin/ls -l /etc/aether-bot      # expect: proof.key and bot.env, -rw------- aether-bot
id -nG | string match -q '*docker*'; and echo "your user is root-equivalent via Docker (accepted risk, #230)"
```

## 4. Deploy the code and the unit (still on the console)

The bot runs reviewed `main` from a root-owned checkout, with only its own libraries (no Core
packages), so nothing running as you can change the code that holds the key.

```fish
/usr/bin/sudo /usr/bin/git clone https://github.com/BoxDelta/aether.git /opt/aether-bot/repo
/usr/bin/sudo /usr/bin/git -C /opt/aether-bot/repo log -1 --oneline        # note this commit
/usr/bin/sudo /usr/bin/env UV_PROJECT_ENVIRONMENT=/opt/aether-bot/venv UV_PYTHON_INSTALL_DIR=/opt/aether-bot/python /usr/bin/uv sync --locked --no-build --no-dev --only-group dispatch --only-group dispatch-bot --project /opt/aether-bot/repo
/usr/bin/sudo /usr/bin/install -o root -g root -m 644 /opt/aether-bot/repo/scripts/systemd/system/aether-bot.service /etc/systemd/system/aether-bot.service
```

`/usr/bin/uv` is the pacman copy (root-owned). `--no-build` installs wheels only, so no package
build runs as root.

**The DNS resolver.** The unit lets the bot reach only the public internet plus one resolver
address, `127.0.0.53` (systemd-resolved's stub). Check yours:

```fish
/usr/bin/cat /etc/resolv.conf | /usr/bin/grep nameserver
# expect: nameserver 127.0.0.53
```

If it shows another address (for example your router's `192.168.x.x`), allow that one address:

```fish
/usr/bin/sudo /usr/bin/systemctl edit aether-bot.service
# in the editor, add these two lines, save, exit:
#   [Service]
#   IPAddressAllow=THE_RESOLVER_ADDRESS
```

**Start it.**

```fish
/usr/bin/sudo /usr/bin/systemctl daemon-reload
/usr/bin/sudo /usr/bin/systemctl enable --now aether-bot.service
/usr/bin/sudo /usr/bin/systemctl status aether-bot.service --no-pager
# expect: active (running)
/usr/bin/sudo /usr/bin/journalctl -u aether-bot.service -n 20 --no-pager
# expect: a line "ready: in 1 server(s)"; no token, no issue text, no error
```

**Checks after starting.**

```fish
/usr/bin/sudo /usr/bin/ss -ltnp | /usr/bin/grep -c aether-bot     # expect: 0 (it listens on nothing)
systemd-analyze security aether-bot.service                       # expect: an exposure level of about 1 to 2 (OK)
```

Then leave the console: **Ctrl+Alt+F2** (or F1) back to the desktop. In Discord the bot is now
online.

## 5. The live test (desktop)

The test issue is public. Use harmless words.

1.  In `#aether-dispatch` type `/task`. Title: `Bot test: ignore this`. Details: `Testing the
    new bot. Close this issue.` Leave files empty. Send. **Expect** (visible only to you): `#N
    created.`
2.  On GitHub, open issue #N. **Expect:** author `boxdelta-dispatch`; labels `dispatch:auto` and
    `dispatch:claude-only`; the body ends with a line `<!-- aether-proof v2 ... -->`. Do not edit
    it yet.
3.  Check the signature (fish, from `~/Projects/aether`):

    ```fish
    uv run --directory ~/Projects/aether-dispatch --group dispatch python -m dispatch verify N
    # expect: one line of JSON with "verified": true, and exit status 0
    ```

4.  Within 15 minutes the dispatcher's timer runs. **Expect:** a Discord post `#N brief ready`
    (the number only) and a brief at `~/Projects/aether-dispatch/.dispatch/briefs/N.md`. (Or run it
    once now: `cd ~/Projects/aether-dispatch; uv run --group dispatch python -m dispatch run`.)
5.  **The edit test.** On GitHub change the issue's title by one word. Run step 3 again.
    **Expect:** exit status 1 and "not valid: the signature does not match this issue". (This is
    what stops a stolen token from editing a bot issue.)
6.  **The stranger test** (optional; needs a second Discord account in the server, not an
    administrator): it should not even see `/task`. If you give it the administrator role for a
    moment, `/task` should show nothing from the bot when it uses the command (no reply, no
    "thinking"). Remove the role afterwards.
7.  **The limit test** (optional): five `/task` in an hour work; the sixth answers "Too many tasks".
8.  Close the test issue: `gh issue close N --comment "bot test done"`.
9.  Write the results (which steps passed) in a comment on #296.

## 6. Updating, rotating, revoking

**Update the bot.** Everything merged to `main` reaches the process that holds the key, so read
the whole diff of the bot's code, libraries and unit before you deploy (a Dependabot bump of
`discord.py` or `aiohttp` counts). From a text console and `/usr/bin/fish --no-config`:

```fish
/usr/bin/sudo /usr/bin/git -C /opt/aether-bot/repo fetch origin main
/usr/bin/sudo /usr/bin/git -C /opt/aether-bot/repo log --oneline HEAD..origin/main
/usr/bin/sudo /usr/bin/git -C /opt/aether-bot/repo diff --stat HEAD origin/main
/usr/bin/sudo /usr/bin/git -C /opt/aether-bot/repo diff HEAD origin/main -- dispatch scripts/systemd pyproject.toml .python-version uv.lock
/usr/bin/sudo /usr/bin/git -C /opt/aether-bot/repo merge --ff-only origin/main
/usr/bin/sudo /usr/bin/env UV_PROJECT_ENVIRONMENT=/opt/aether-bot/venv UV_PYTHON_INSTALL_DIR=/opt/aether-bot/python /usr/bin/uv sync --locked --no-build --no-dev --only-group dispatch --only-group dispatch-bot --project /opt/aether-bot/repo
/usr/bin/sudo /usr/bin/install -o root -g root -m 644 /opt/aether-bot/repo/scripts/systemd/system/aether-bot.service /etc/systemd/system/aether-bot.service
/usr/bin/sudo /usr/bin/systemctl daemon-reload
/usr/bin/sudo /usr/bin/systemctl restart aether-bot.service
```

**Rotate the GitHub token** (before it expires): repeat step 2, then replace the line:

```fish
read -s -P 'new GitHub token: ' tok; and /usr/bin/sudo /usr/bin/sed -i '/^BOT_GITHUB_TOKEN=/d' /etc/aether-bot/bot.env; and printf 'BOT_GITHUB_TOKEN=%s\n' $tok | /usr/bin/sudo -u aether-bot /usr/bin/tee -a /etc/aether-bot/bot.env >/dev/null; set -e tok
/usr/bin/sudo /usr/bin/systemctl restart aether-bot.service
```

Then delete the old token in `boxdelta-dispatch`'s settings.

**Reset the Discord token:** Discord developer page → Bot → Reset Token; replace
`DISCORD_BOT_TOKEN` the same way (use the `sed` line with that name); restart.

**Rotate the signing key** (proofs in flight stop verifying; send open tasks again):

```fish
/usr/bin/sudo /usr/bin/systemctl stop aether-bot.service
/usr/bin/sudo /usr/bin/rm /etc/aether-bot/proof.key
/usr/bin/sudo -u aether-bot /usr/bin/sh -c 'umask 077; /usr/bin/openssl genpkey -algorithm ed25519 -out /etc/aether-bot/proof.key'
/usr/bin/sudo -u aether-bot /usr/bin/openssl pkey -in /etc/aether-bot/proof.key -pubout | /usr/bin/sudo /usr/bin/tee /etc/aether-dispatch/proof.pub >/dev/null
/usr/bin/sudo /usr/bin/systemctl start aether-bot.service
```

**Stop signing at once:** `/usr/bin/sudo /usr/bin/systemctl disable --now aether-bot.service`.
To make every earlier signature invalid, replace `/etc/aether-dispatch/proof.pub` with a new public key.

**Revoke a token:** delete it in `boxdelta-dispatch`'s settings (GitHub), or Reset Token (Discord).
Each is independent of the other and of the dispatcher's token.

## If something fails

-   **The service does not start; the journal says `aether-bot: bot.env: ...`**: the file is missing,
    not mode 600, not owned by `aether-bot`, or a setting is missing. The message names the field,
    never a value. Fix the file (section 3c) and `systemctl restart`.
-   **`discord.py is not installed`**: the venv is missing the group; repeat the `uv sync` line.
-   **The journal shows name-resolution errors ("Temporary failure in name resolution")**: either the
    resolver address is not allowed (section 4: `IPAddressAllow`), or your system resolves names over a
    local socket the unit blocks. In the second case run
    `/usr/bin/sudo /usr/bin/systemctl edit aether-bot.service` and add
    `[Service]` / `RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX`, then restart.
-   **`/task` is not offered in Discord**: the command is registered for your server only and shown
    only to administrators. Check you are in the right server, that the bot is online, and that the
    journal says `ready: in 1 server(s)`. The first start syncs the command (a few seconds).
-   **`/task` says "The application did not respond"** for you: the bot did not recognise you. Check
    the three IDs in `bot.env` against Discord (a stranger gets exactly this, by design).
-   **`#N was created but could not be signed`**: GitHub refused the edit. The issue stays unsigned
    and the dispatcher skips it. Close it and send the task again.
-   **The bot left a server**: it leaves any server that is not `BOT_GUILD_ID`. That is intended.
-   **The dispatcher refuses a bot issue** ("bot issue without a valid signature: ..."): check
    `/etc/aether-dispatch/proof.pub` and `owner_id` exist and are root-owned, and that
    the dispatcher's timer unit uses `--group dispatch` (PR 3 note).
