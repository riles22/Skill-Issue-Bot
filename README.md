# Skill Issue Bot

![CI](https://github.com/riles22/Skill-Issue-Bot/actions/workflows/ci.yml/badge.svg)

A Discord soundboard you can host yourself. Join a voice channel and type
`!airhorn truck` to try it. The bot plays the clip, then leaves the channel.
It includes the original **Airhorn Solutions** sounds.

**[Set up the bot](#setup)** · [Browse commands](#commands) · [Add custom sounds](#custom-sounds-local-files-no-youtube)

## Commands

| Command  | What it does                        |
|----------|-------------------------------------|
| `!skill` | Plays the "skill" clip (YouTube)    |
| `!ded`   | Plays the "ded" clip (YouTube)      |
| `!clips` | Lists all available clips & horns   |
| `!leave` | Disconnects the bot from voice      |

### Airhorn Solutions

The classic [airhornbot](https://github.com/discord/airhornbot) sound
collections, with the original audio, weights, aliases, and behavior:

| Command | Aliases | Sounds |
|---------|---------|--------|
| `!airhorn` | — | default, reverb, spam, tripletap, fourtap, distant, echo, clownfull, clownshort, clownspam, highfartlong, highfartshort, midshort, truck |
| `!anotha` | `!anothaone` | one, one_classic, one_echo — always chased by a random airhorn |
| `!johncena` | `!cena` | airhorn, echo, full, jc, nameis, spam |
| `!ethan` | `!eb` `!ethanbradberry` `!h3h3` | areyou_classic, areyou_condensed, areyou_crazy, areyou_ethan, classic, echo, high, slowandlow, cuts, beat, sodiepop |
| `!stan` | `!stanislav` | herd, moo, x3 |
| `!birthday` | `!bday` | horn, horn3, sadhorn, weakhorn |
| `!wowthatscool` | `!wtc` | thatscool |

A bare command plays a weighted-random sound from its collection, just like
the original; add a sound name to pick one (e.g. `!airhorn truck`). Sounds are
the original pre-encoded Opus `.dca` files played natively — no ffmpeg or
re-encoding involved (see [sounds/README.md](sounds/README.md) for credits).

Each command has its own short per-server cooldown (one use per 3 seconds), so
friends can fire different sounds back to back but nobody can spam one. A typo
doesn't use it up. Triggering a new clip while one is playing interrupts it.
`!help airhorn` lists a command's sounds. The bot joins
deafened — it only ever speaks — and nothing it posts can ping a user, a role,
or `@everyone`, so a clip title is never able to notify a server.

### Adding a clip

Add one line to the `CLIPS` dict in `app.py`:

```python
CLIPS = {
    'skill': 'https://www.youtube.com/watch?v=LuE0QMHErQo',
    'ded': 'https://www.youtube.com/watch?v=-LTtripsg5U',
    'mynewclip': 'https://www.youtube.com/watch?v=...',
}
```

The command (`!mynewclip`) is registered automatically.

### Custom sounds (local files, no YouTube)

Any audio file dropped in the custom sounds folder becomes a command, named
after the file: `skill.m4a` → `!skill`, `bruh.mp3` → `!bruh`. Common formats
work (mp3, m4a, ogg, opus, webm, wav, flac, aac — plus pre-encoded `.dca`),
and file names must use only letters, digits and underscores. A file named
like one of the YouTube clips **replaces** it — which is also the easiest way
to make `!skill`/`!ded` immune to YouTube's cloud-IP blocking:

1. On your own computer, grab the audio once —
   `yt-dlp -f bestaudio -o skill.m4a "https://www.youtube.com/watch?v=..."` —
   or use any audio file you already have.
2. Copy it to the host: `scp skill.m4a ubuntu@your-vm:~/custom-sounds/`
3. Compose already mounts a `./custom-sounds` folder next to `compose.yaml`,
   so with compose just copy the files there. With a bare `docker run`, mount
   the folder yourself:

   ```bash
   docker run -d --name skill-issue-bot --restart unless-stopped \
     --log-opt max-size=10m --log-opt max-file=3 \
     -e DISCORD_TOKEN=your-token-here \
     -v /home/ubuntu/custom-sounds:/custom-sounds:ro \
     ghcr.io/riles22/skill-issue-bot:latest
   ```

The folder is scanned at startup, so restart after adding files
(`docker restart skill-issue-bot`). Outside Docker, point the
`CUSTOM_SOUNDS_DIR` environment variable at your folder.

Custom sound files stay out of this repository on purpose: the airhorn
sounds are MIT-licensed, but audio ripped from YouTube generally is not
redistributable, so it belongs in your deployment, not in git (the
`custom-sounds/` folder is git-ignored for exactly that reason).

## Setup

### 1. Create the Discord application

1. Go to the [Discord Developer Portal](https://discord.com/developers/applications)
   and create an application.
2. Under **Bot**, copy the bot token.
3. Still under **Bot**, enable the **Message Content Intent** (privileged; the
   `!` commands do not work without it).
4. Under **OAuth2 → URL Generator**, pick the `bot` scope with permissions
   *View Channels*, *Send Messages*, *Connect*, and *Speak*, then use the
   generated URL to invite the bot to your server.

### 2. Configure the token

```bash
cp .env.example .env
# then paste your token into .env
```

The token is read from the `DISCORD_TOKEN` environment variable, so on cloud
platforms you can set it directly instead of shipping a `.env` file. Never
commit the real `.env` (it is git- and docker-ignored).

### 3a. Run with Docker (recommended)

```bash
docker compose up -d --build
```

Or without compose:

```bash
docker build -t skill-issue-bot .
docker run --env-file .env skill-issue-bot
```

### 3b. Run locally

Requires Python 3.11+ and `ffmpeg` available on your `PATH` (plus libopus,
which ffmpeg installs pull in on most systems). ffmpeg is only used for the
YouTube clips — the airhorn sounds play without it.

```bash
pip install -r requirements.txt
python app.py
```

## Hosting (running it off your own machine, for free)

The bot is a small always-on worker — it needs no open ports, no domain, and
about 256–512 MB of RAM. It must stay connected 24/7, which rules out free
PaaS tiers that sleep on idle (Render, Koyeb, Replit). The genuinely free
paths are a free cloud VM or spare hardware at home.

On any host with Docker, clone the repo and start the published image (built
for both x86 and ARM on every push to `main`, but only after CI passes):

```bash
git clone https://github.com/riles22/Skill-Issue-Bot.git ~/Skill-Issue-Bot
cd ~/Skill-Issue-Bot
cp .env.example .env   # paste your token
docker compose pull && docker compose up -d
```

It comes back by itself after crashes and reboots. If a container started with
a plain `docker run` already exists, remove it first with
`docker rm -f skill-issue-bot`; the shared name is what stops two copies from
running side by side on one host.

### Keeping the host up to date

Nothing updates a running container by itself, and an old yt-dlp eventually
stops working with YouTube. This adds a weekly job (Mondays at 5 am, host time)
that fetches the newest image, restarts the bot only if it changed, and deletes
the old one. Run it as a user who can run `docker` without `sudo`:

```bash
(crontab -l 2>/dev/null; echo '0 5 * * 1 cd ~/Skill-Issue-Bot && docker compose pull -q && docker compose up -d && docker image prune -f') | crontab -
```

To go back to an earlier version, change `:latest` in `compose.yaml` to a
release such as `:1.1.0` (or a full commit SHA) and run `docker compose up -d`.

### Getting an alert when it goes down

Docker restarts a crashed bot but never tells you about one that stays down.
A free [healthchecks.io](https://healthchecks.io) check does, whether the bot,
Docker or the whole machine died:

1. Create a check with a period of 5 minutes and a grace time of 5 minutes, and
   add Discord (or email) under Integrations.
2. Put its ping address in `.env` as `UPTIME_PING_URL=https://hc-ping.com/...`
   and run `docker compose up -d`.

The bot fetches that address every 5 minutes, but only while it is really
connected to Discord. Treat the address as private.

### Option A: Oracle Cloud Always Free (a real $0-forever VM)

1. Sign up at [oracle.com/cloud/free](https://www.oracle.com/cloud/free/).
   A card is required for identity verification, but Always Free resources
   never bill.
2. Create a Compute instance: shape **VM.Standard.E2.1.Micro** (x86, 1 GB —
   always available) or **Ampere A1** (ARM, more RAM but region capacity
   varies). Pick an Ubuntu image and add your SSH key.
3. SSH in, install Docker (`curl -fsSL https://get.docker.com | sh`), then
   follow the steps above.

Two catches: Oracle [may reclaim idle Always Free
machines](https://docs.oracle.com/en-us/iaas/Content/FreeTier/resourceref.htm),
and a soundboard bot is idle nearly all the time, so set up the alert above.
YouTube also blocks most cloud addresses, so save the YouTube clips as
[custom sounds](#custom-sounds-local-files-no-youtube).

Google Cloud's **e2-micro** (in `us-west1`/`us-central1`/`us-east1`) is an
equivalent always-free alternative, with the same card-for-verification
caveat.

### Option B: spare hardware at home

A Raspberry Pi (3 or newer), an old laptop, or any box that can stay plugged
in works fine — the published image includes ARM builds, so the same steps
apply. Nobody reclaims it for being idle, and YouTube rarely blocks home
addresses. Electricity cost for a Pi is a few dollars a year.

### Notes

- **Run exactly one instance.** Two copies on the same token both answer
  every command — stop the local one once the hosted one is online.
- **Skip third-party "free Discord bot hosting" sites.** They require handing
  over your bot token and tend to be unreliable.
- Paid-but-easy managed options (Railway, Render/Fly worker services,
  ~$5/mo) also deploy this repo directly from GitHub if you ever change your
  mind.

## Tests and linting

```bash
python -m unittest -v
pip install -r requirements-dev.txt && ruff check .
```

The unit tests mock `discord.py`, `yt-dlp`, and `python-dotenv`, so they run
without any dependencies installed. Lint rules live in `ruff.toml`.

`smoke_check.py` covers what that leaves out. It loads the real libraries and
checks that voice can start, ffmpeg can stream, and every command and alias is
registered. It needs no token and never contacts Discord:

```bash
docker run --rm --network none skill-issue-bot python smoke_check.py
```

CI runs, on every PR and every push to `main`: the tests against the exact
pinned dependency set the image ships, the same tests on Python 3.11 and 3.13
(dependency-free, which is what makes the "Python 3.11+" claim above a checked
one rather than a hopeful one), `ruff`, a Docker image build, and
`smoke_check.py` inside that image. Pushes to `main` (and `v*` release tags)
additionally publish the GHCR image, but only after all of those checks pass. A
Trivy vulnerability scan runs before publishing as a warning; it doesn't block,
so a new finding can't hold up an urgent fix. Release tags (`git tag v1.0.0 &&
git push --tags`) also publish semver image tags (`:1.0.0`, `:1.0`) alongside
`:latest`.

Dependabot opens weekly update PRs: one for yt-dlp and one for the other Python
packages, plus GitHub Actions and the 3.12 base image.

Runtime dependencies are locked in `constraints.txt`, so CI and the Docker
image install the exact same tested set. To refresh the lock after editing
`requirements.txt`:

```bash
uv pip compile requirements.txt --python-version 3.12 -o constraints.txt
```

### Manual smoke test

CI cannot exercise real Discord voice (the unit tests mock it), so before
merging changes that touch playback — and before tagging a release — run the
bot against a real server once and check:

1. `!skill` / `!ded` — YouTube extraction still works
2. `!airhorn` — DCA playback works
3. `!anotha` — chained playback (DJ Khaled followed by an airhorn)
4. Interrupting a playing clip with another command
5. Moving the bot between voice channels mid-clip, both by dragging it and by
   playing a sound from another channel
6. Leaving the bot alone with only other bots (it should disconnect)
7. `!leave` while a clip is playing
8. Leaving the voice channel yourself while a clip is playing, then running
   another command (it should say you are not connected, not error out)
9. `docker stop` during playback (clean voice disconnect, no zombie session)
10. The published multi-arch image on the intended host (`docker ps` should
    report the container healthy once the bot is connected)

## Operational notes

- **Keep `yt-dlp` fresh.** YouTube changes constantly; if clips stop playing
  with extraction errors, merge Dependabot's latest yt-dlp PR and update the
  host (`docker compose pull && docker compose up -d`).
- **YouTube blocks most cloud/datacenter IPs.** If the logs show
  `Sign in to confirm you're not a bot` on a cloud VM (Oracle, GCP, AWS, …),
  YouTube is refusing the host's IP, not malfunctioning — home IPs rarely hit
  this. The fix is giving yt-dlp account cookies, exactly as its error
  message suggests:
  1. On your own computer, sign in to YouTube — **use a throwaway Google
     account**; the cookie file grants access to that account, so treat it
     like a password and never use your main account.
  2. Export cookies in Netscape format with a browser extension such as "Get
     cookies.txt LOCALLY" ([exporting tips](https://github.com/yt-dlp/yt-dlp/wiki/Extractors#exporting-youtube-cookies)).
  3. Copy the file to the host (`scp cookies.txt ubuntu@your-vm:~/`) and run
     the container with it mounted:

     ```bash
     docker run -d --name skill-issue-bot --restart unless-stopped \
       --log-opt max-size=10m --log-opt max-file=3 \
       -e DISCORD_TOKEN=your-token-here \
       -e YTDLP_COOKIES=/cookies.txt \
       -v /home/ubuntu/cookies.txt:/cookies.txt:ro \
       ghcr.io/riles22/skill-issue-bot:latest
     ```

  A read-only mount is fine — the bot hands yt-dlp a private writable copy
  (YouTube rotates cookie values on use). If clips stop working months later,
  re-export the cookies. The airhorn commands never need any of this — they
  play local files.
- **YouTube extraction is bounded.** Individual network calls time out after
  10 seconds (with 2 retries) and a whole extraction is capped at 30 seconds.
  Extraction runs in its own small thread pool, before the bot joins voice or
  takes the per-server playback lock, and a play command superseded by a newer
  one while still extracting is dropped — so a hung or slow YouTube fetch
  can't wedge a server's playback or cut off a newer clip. Airhorn sounds are
  unaffected either way (they play from local files).
- The bot shuts down cleanly on SIGTERM (`docker stop`, platform redeploys),
  disconnecting from voice before exiting. Queued YouTube extractions are
  dropped at that point; one already in flight still has to finish, but
  yt-dlp's socket timeout and retry limit bound how long that takes.
- **A rejected token fails loudly and readably.** A wrong or revoked
  `DISCORD_TOKEN` exits with a one-line message naming the cause instead of a
  `LoginFailure` traceback.
- **A missing sound file is reported, not mimed.** Configured sounds are
  checked against `sounds/` at startup (a warning lists any that are absent),
  and a horn command whose file is missing says so in chat rather than
  joining the channel to play silence.
- `compose.yaml` caps container logs at 3 × 10 MB. If you run the image with
  a bare `docker run` on a long-lived host, pass `--log-opt max-size=10m
  --log-opt max-file=3` yourself — the default json-file driver never rotates.
- **The container health check tracks the Discord connection, not the
  process.** While connected, the bot touches the file named by
  `HEALTH_FILE` every 30 seconds; the Docker `HEALTHCHECK` fails once that
  file goes stale. So `docker ps` reporting `unhealthy` means "running but
  not connected to Discord" — check the token and the logs. Outside Docker,
  set `HEALTH_FILE` yourself or leave it unset to disable the heartbeat.
- **The bot doesn't linger.** It normally leaves when a clip ends. If a dropped
  connection gets in the way, a check every 5 seconds makes it leave any
  channel where it has nothing to play, and `!leave` works in that state too.
- Error replies in Discord are deliberately generic; the full exception and
  traceback are always in the container logs (`docker logs skill-issue-bot`).

## License

[MIT](LICENSE)
