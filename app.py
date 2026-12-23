import asyncio
import logging
import os
import random
import re
import shutil
import signal
import tempfile
import time
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

import discord
import yt_dlp
from discord.ext import commands
from dotenv import load_dotenv

log = logging.getLogger(__name__)

# Load .env before anything reads configuration: some settings (the custom
# sounds directory) are read at import time.
load_dotenv()


class _HelpCommand(commands.DefaultHelpCommand):
    """The stock !help, minus its advice about categories this bot lacks."""

    def get_ending_note(self):
        return 'Type !help and a command, e.g. !help airhorn, to see its sounds.'


# Initialize the bot with intents
intents = discord.Intents.default()
intents.message_content = True
intents.voice_states = True
bot = commands.Bot(
    command_prefix='!',
    intents=intents,
    help_command=_HelpCommand(no_category='Commands', show_parameter_descriptions=False),
    # Nothing this bot says should ever ping anyone. Clip titles come from
    # YouTube, so without this a video named "@everyone" would notify a whole
    # server every time someone ran the command.
    allowed_mentions=discord.AllowedMentions.none(),
)

# YouTube soundboard clips: each entry becomes a bot command (e.g. !skill)
CLIPS = {
    'skill': 'https://www.youtube.com/watch?v=LuE0QMHErQo',
    'ded': 'https://www.youtube.com/watch?v=-LTtripsg5U',
}

# Local custom clips: every audio file in this directory becomes a command
# named after the file (skill.m4a -> !skill), played straight from disk — no
# YouTube involved. A file named like a CLIPS entry replaces that YouTube
# clip. The directory is optional; in Docker, mount sounds at /custom-sounds.
CUSTOM_SOUNDS_DIR = os.getenv('CUSTOM_SOUNDS_DIR', '/custom-sounds')
CUSTOM_SOUND_TYPES = ('.dca', '.mp3', '.m4a', '.ogg', '.opus', '.webm',
                      '.wav', '.flac', '.aac')


def _scan_custom_sounds(directory=None):
    """Maps command names to the audio files in the custom sounds dir."""
    directory = directory or CUSTOM_SOUNDS_DIR
    if not os.path.isdir(directory):
        return {}
    try:
        entries = sorted(os.listdir(directory))
    except OSError as exc:
        # A mounted directory the container user can't read must degrade
        # like every other optional resource, not crash-loop the bot
        log.warning('Cannot read custom sounds directory %s (%s); ignoring it',
                    directory, exc)
        return {}
    sounds = {}
    for entry in entries:
        if not os.path.isfile(os.path.join(directory, entry)):
            continue  # e.g. a stray subdirectory named like an audio file
        stem, ext = os.path.splitext(entry)
        if ext.lower() not in CUSTOM_SOUND_TYPES:
            continue
        name = stem.lower()
        if not re.fullmatch(r'[a-z0-9_]+', name):
            log.warning('Ignoring custom sound %r: file names must use only '
                        'letters, digits and underscores', entry)
            continue
        if name in sounds:
            log.warning('Ignoring custom sound %r: %r already provides !%s',
                        entry, os.path.basename(sounds[name]), name)
            continue
        sounds[name] = os.path.join(directory, entry)
    if sounds:
        log.info('Loaded %d custom sound(s) from %s: %s',
                 len(sounds), directory, ', '.join(sorted(sounds)))
    return sounds


CUSTOM_SOUNDS = _scan_custom_sounds()

# YouTube-DL options (streaming only, nothing is downloaded)
YDL_OPTS = {
    'format': 'bestaudio/best',
    'noplaylist': True,
    'quiet': True,
    # Bounds each network operation; EXTRACT_TIMEOUT caps the job as a whole
    'socket_timeout': 10,
    'retries': 2,
    'extractor_args': {
        'youtube': {
            'player_client': ['default']
        }
    }
}

# Outer deadline on a whole extraction: yt-dlp makes many network calls, so
# socket_timeout alone doesn't bound a long series of slow-but-successful ones
EXTRACT_TIMEOUT = 30  # seconds

# Joining voice happens while holding a guild's playback lock, so it
# gets a tighter bound than discord.py's 30s default. A join that fails can
# still block the server for twice this long, because discord.py then waits up
# to the same time again for Discord to confirm that the bot left.
VOICE_CONNECT_TIMEOUT = 15  # seconds

# How long a play command waits for the previous connection to finish closing
# (or to recover, if it dropped) before giving up on it and joining afresh
VOICE_SETTLE_TIMEOUT = 3  # seconds

# Reconnect flags keep the stream alive if YouTube drops the connection mid-clip
FFMPEG_OPTS = {
    'before_options': '-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5',
    'options': '-vn',
}

# ---------------------------------------------------------------------------
# Airhorn Solutions sound collections
#
# Recreates the classic airhornbot by Discord (github.com/discord/airhornbot,
# MIT licensed). Sound names, weights, command aliases, and the chain behavior
# are transcribed from the original Go bot; the .dca files in sounds/ are the
# original audio. Weights skew the random pick when no sound name is given.
# ---------------------------------------------------------------------------

SOUNDS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'sounds')

AIRHORN = {
    'prefix': 'airhorn',
    'commands': ['airhorn'],
    'sounds': {
        'default': 1000,
        'reverb': 800,
        'spam': 800,
        'tripletap': 800,
        'fourtap': 800,
        'distant': 500,
        'echo': 500,
        'clownfull': 250,
        'clownshort': 250,
        'clownspam': 250,
        'highfartlong': 200,
        'highfartshort': 200,
        'midshort': 100,
        'truck': 10,
    },
}

KHALED = {
    'prefix': 'another',
    'commands': ['anotha', 'anothaone'],
    'sounds': {'one': 1, 'one_classic': 1, 'one_echo': 1},
    # DJ Khaled is always followed by an airhorn, as the prophecy foretold
    'chain_with': AIRHORN,
}

CENA = {
    'prefix': 'jc',
    'commands': ['johncena', 'cena'],
    'sounds': {'airhorn': 1, 'echo': 1, 'full': 1, 'jc': 1, 'nameis': 1, 'spam': 1},
}

ETHAN = {
    'prefix': 'ethan',
    'commands': ['ethan', 'eb', 'ethanbradberry', 'h3h3'],
    'sounds': {
        'areyou_classic': 100,
        'areyou_condensed': 100,
        'areyou_crazy': 100,
        'areyou_ethan': 100,
        'classic': 100,
        'echo': 100,
        'high': 100,
        'slowandlow': 100,
        'cuts': 30,
        'beat': 30,
        'sodiepop': 1,
    },
}

COW = {
    'prefix': 'cow',
    'commands': ['stan', 'stanislav'],
    'sounds': {'herd': 10, 'moo': 10, 'x3': 1},
}

BIRTHDAY = {
    'prefix': 'birthday',
    'commands': ['birthday', 'bday'],
    'sounds': {'horn': 50, 'horn3': 30, 'sadhorn': 25, 'weakhorn': 25},
}

WOW = {
    'prefix': 'wow',
    'commands': ['wowthatscool', 'wtc'],
    'sounds': {'thatscool': 50},
}

SOUND_COLLECTIONS = [AIRHORN, KHALED, CENA, ETHAN, COW, BIRTHDAY, WOW]

# A single 20ms frame of Opus silence
OPUS_SILENCE_FRAME = b'\xf8\xff\xfe'


class DCASource(discord.AudioSource):
    """Streams pre-encoded Opus frames from .dca files (the airhornbot format).

    A .dca file is a sequence of Opus frames, each prefixed with an int16
    little-endian length. Because the audio is already Opus, no ffmpeg or
    re-encoding is involved. Multiple files play back to back with a short
    silence gap between them (the original bot's 250ms "part delay").
    """

    GAP_FRAMES = 12  # 12 x 20ms = ~250ms between chained sounds

    def __init__(self, *paths):
        self._paths = list(paths)
        self._file = None
        self._gap_remaining = 0

    def is_opus(self):
        return True

    def _open_next(self):
        if not self._paths:
            return False
        self._file = open(self._paths.pop(0), 'rb')
        magic = self._file.read(4)
        if magic == b'DCA1':
            # DCA v1 has a JSON metadata block after the magic; skip it
            meta_length = int.from_bytes(self._file.read(4), 'little', signed=True)
            self._file.read(max(meta_length, 0))
        else:
            self._file.seek(0)
        return True

    def _read_frame(self):
        header = self._file.read(2)
        if len(header) < 2:
            return b''
        size = int.from_bytes(header, 'little', signed=True)
        if size <= 0:
            return b''
        frame = self._file.read(size)
        return frame if len(frame) == size else b''

    def read(self):
        while True:
            if self._gap_remaining > 0:
                self._gap_remaining -= 1
                return OPUS_SILENCE_FRAME
            if self._file is None:
                if not self._open_next():
                    return b''
            frame = self._read_frame()
            if frame:
                return frame
            self._file.close()
            self._file = None
            if not self._paths:
                return b''
            self._gap_remaining = self.GAP_FRAMES

    def cleanup(self):
        if self._file is not None:
            self._file.close()
            self._file = None


class FFmpegClip(discord.FFmpegPCMAudio):
    """An ffmpeg clip that raises if it never produces any sound.

    discord.py does check ffmpeg's exit status, but at the instant the output
    ends, which is usually just before there is one, so a dead link or a
    broken file would otherwise look like a clip that played.
    """

    _produced_audio = False

    def read(self):
        frame = super().read()
        if frame:
            self._produced_audio = True
        elif not self._produced_audio:
            raise RuntimeError('ffmpeg produced no audio')
        return frame


def _sound_path(collection, name):
    return os.path.join(SOUNDS_DIR, f"{collection['prefix']}_{name}.dca")


def _pick_sound(collection):
    """Weighted-random sound pick, like the original bot."""
    names = list(collection['sounds'])
    weights = list(collection['sounds'].values())
    return random.choices(names, weights=weights)[0]


# Per-guild state: the lock serializes plays within a guild, the request
# counter orders plays by command arrival (so a slow extraction can't stomp a
# newer clip), and the generation counter lets the after-play callback tell
# "clip finished" apart from "clip was interrupted by a newer one".
_play_locks = defaultdict(asyncio.Lock)
_play_requests = defaultdict(int)
_play_generation = defaultdict(int)


@bot.event
async def on_ready():
    log.info('%s has connected to Discord!', bot.user)


def _check_sound_files():
    """Returns the names of configured sounds that have no file on disk."""
    missing = []
    for collection in SOUND_COLLECTIONS:
        for name in collection['sounds']:
            if not os.path.isfile(_sound_path(collection, name)):
                missing.append(f"{collection['prefix']}_{name}.dca")
    if missing:
        log.warning('Missing %d sound file(s) in %s: %s',
                    len(missing), SOUNDS_DIR, ', '.join(missing))
    return missing


async def _reply(ctx, message):
    """Sends a chat message, tolerating a channel the bot can't post in.

    Every reply here is advisory. If the bot is missing Send Messages (or
    Discord is having a bad day), that must not turn into an unhandled error
    on top of whatever we were already reporting.
    """
    try:
        await ctx.send(message)
    except discord.HTTPException:
        log.warning('Could not send a reply in guild %s: %s',
                    getattr(ctx.guild, 'id', None), message)


async def _show_typing(ctx):
    """Shows "typing..." for up to 10 seconds, so a slow fetch isn't silent."""
    try:
        await ctx.typing()
    except discord.HTTPException:
        pass  # purely cosmetic


def _caller_channel(ctx):
    """The voice channel the command's author is in, or None."""
    voice = getattr(ctx.author, 'voice', None)
    return voice.channel if voice is not None else None


async def _joinable_channel(ctx):
    """The caller's voice channel, or None (after saying why) if unusable.

    Discord never answers a join it won't allow, so without this check the
    attempt hangs until it times out, with the whole server waiting behind it.
    """
    channel = _caller_channel(ctx)
    if channel is None:
        await _reply(ctx, "You are not connected to a voice channel.")
        return None
    vc = ctx.voice_client
    if vc is not None and vc.is_connected() and vc.channel == channel:
        return channel  # already in there, e.g. because someone moved the bot
    perms = channel.permissions_for(ctx.guild.me)
    if not (perms.view_channel and perms.connect and perms.speak):
        await _reply(ctx, "I can't join or speak in that voice channel.")
        return None
    # The bot itself may still be listed while it leaves after a clip. Move
    # Members is what lets a member into a full channel.
    others = [user_id for user_id in channel.voice_states if user_id != ctx.guild.me.id]
    if (channel.user_limit and len(others) >= channel.user_limit
            and not perms.move_members):
        await _reply(ctx, "That voice channel is full.")
        return None
    return channel


async def _ready_to_play(ctx):
    """Guards shared by all play commands. Returns False if we can't play."""
    if ctx.guild is None:
        await _reply(ctx, "This command only works in a server.")
        return False
    if await _joinable_channel(ctx) is None:
        # Nothing played, so don't make them wait to try again
        ctx.command.reset_cooldown(ctx)
        return False
    return True


async def _settled_voice_client(ctx):
    """The guild's working voice client, or None if there isn't one.

    Just after a clip the old connection is still closing, and a dropped one
    is still reconnecting. Neither can play anything, so wait for it to go
    away or recover, and force it closed if it does neither.
    """
    deadline = time.monotonic() + VOICE_SETTLE_TIMEOUT
    while ctx.voice_client is not None and not ctx.voice_client.is_connected():
        if time.monotonic() >= deadline:
            await ctx.voice_client.disconnect(force=True)
            return None
        await asyncio.sleep(0.05)
    return ctx.voice_client


async def _connect_to(ctx, channel):
    """Joins `channel`, leaving any other one. Returns None if it failed."""
    try:
        vc = await _settled_voice_client(ctx)
        if vc is not None and vc.channel == channel:
            return vc
        if vc is not None:
            # Not vc.move_to(): discord.py 2.7 can go on listening to the old
            # connection's socket for 30s after joining, so moving mid-clip
            # times out, and it only logs that instead of raising.
            await vc.disconnect(force=True)
        # self_deaf because the bot only ever speaks — a deafened client
        # isn't sent anyone else's audio.
        return await channel.connect(timeout=VOICE_CONNECT_TIMEOUT, self_deaf=True)
    except Exception:
        # Exception text can leak URLs/paths/library internals; log it, but
        # keep the chat message stable.
        log.exception('Failed to connect to voice channel')
        await _reply(ctx, "Couldn't connect to the voice channel. Check the bot logs for details.")
        return None


async def _finish_clip(ctx, vc, generation, error):
    """Leaves voice after a clip ends, unless a newer one has taken over."""
    if _play_generation[ctx.guild.id] != generation:
        return
    # Without force, discord.py ignores this while it is reconnecting a
    # dropped connection, then rejoins with nothing left to play.
    await vc.disconnect(force=True)
    if error:
        await _reply(ctx, "That clip failed to play. Check the bot logs for details.")


def _make_after_playing(ctx, vc, generation):
    def after_playing(error):
        """Runs on the audio thread when a clip ends or is interrupted."""
        if error:
            log.error('Player error: %s', error)
        coro = _finish_clip(ctx, vc, generation, error)
        try:
            asyncio.run_coroutine_threadsafe(coro, bot.loop)
        except RuntimeError:
            # The audio thread can outlive the event loop during shutdown. The
            # loop closing already tore the voice connection down, so there is
            # nothing left to disconnect.
            coro.close()
            log.debug('Event loop closed before disconnecting guild %s', ctx.guild.id)
    return after_playing


async def _play_source(ctx, make_source, request=None):
    """Joins the caller and plays make_source(). Returns True once it starts.

    `request` is the play-request slot of a command that did slow work first:
    if a newer command has claimed the guild since, this one is stale and
    drops silently rather than replace a newer clip with an older one.
    """
    guild_id = ctx.guild.id
    async with _play_locks[guild_id]:
        if request is not None and _play_requests[guild_id] != request:
            log.info('Dropping stale play request for guild %s', guild_id)
            return False

        # Checked again because the caller may have left or switched channels
        # while this command waited its turn. It has to come before claiming a
        # generation: the clip it would replace still needs to leave when done.
        channel = await _joinable_channel(ctx)
        if channel is None:
            return False

        # Claim a new generation: if we interrupt a running clip below, its
        # after-play callback must not disconnect the bot underneath us.
        _play_generation[guild_id] += 1
        generation = _play_generation[guild_id]

        vc = await _connect_to(ctx, channel)
        if vc is None:
            return False

        # Stop any currently playing audio
        if vc.is_playing():
            vc.stop()

        # Check if still connected before playing
        if not vc.is_connected():
            await _reply(ctx, "Bot is not connected to a voice channel.")
            return False

        try:
            vc.play(make_source(), after=_make_after_playing(ctx, vc, generation))
        except Exception:
            log.exception('Error starting playback')
            await _reply(ctx, "Couldn't start playback. Check the bot logs for details.")
            if not vc.is_playing():
                await vc.disconnect(force=True)
            return False
        return True


# Extractions get their own small pool: a deadline-abandoned extraction keeps
# its thread busy until yt-dlp gives up, and those zombies must not starve the
# event loop's default executor (which discord.py and the rest of the app use).
_extract_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix='yt-extract')

# Lazily created writable copy of the YTDLP_COOKIES file (None until made)
_cookie_cache = None


def _cookie_file():
    """Returns a writable copy of the YTDLP_COOKIES file, or None if unset.

    YouTube refuses most datacenter/cloud IPs without account cookies ("Sign
    in to confirm you're not a bot"), so hosts can point YTDLP_COOKIES at a
    Netscape-format cookies.txt. yt-dlp rewrites the cookie file with rotated
    values, so it gets a private writable copy rather than the original,
    which may be a read-only mount.
    """
    global _cookie_cache
    src = os.getenv('YTDLP_COOKIES')
    if not src:
        return None
    if _cookie_cache is None:
        if not os.path.isfile(src):
            log.warning('YTDLP_COOKIES=%s does not exist; ignoring it', src)
            return None
        fd, path = tempfile.mkstemp(prefix='yt-cookies-', suffix='.txt')
        with os.fdopen(fd, 'wb') as out, open(src, 'rb') as f:
            shutil.copyfileobj(f, out)
        _cookie_cache = path
    return _cookie_cache


def _ydl_opts():
    """YDL_OPTS plus the optional cookie file.

    Resolved per-extraction rather than at import so a .env loaded in _main
    (or a cookie file mounted after startup) is honored.
    """
    cookies = _cookie_file()
    if cookies:
        return {**YDL_OPTS, 'cookiefile': cookies}
    return dict(YDL_OPTS)


async def _extract_audio(url):
    """Resolves stream info for a YouTube URL in a worker thread.

    Raises TimeoutError after EXTRACT_TIMEOUT. The worker thread
    can't be killed and runs to completion, but nothing waits on it.
    """
    def extract():
        with yt_dlp.YoutubeDL(_ydl_opts()) as ydl:
            return ydl.extract_info(url, download=False)

    loop = asyncio.get_running_loop()
    return await asyncio.wait_for(
        loop.run_in_executor(_extract_pool, extract), EXTRACT_TIMEOUT)


async def play_audio(ctx, url):
    """Joins voice and plays audio streamed from a YouTube URL."""
    if not await _ready_to_play(ctx):
        return

    guild_id = ctx.guild.id

    # Claim a request slot before extracting so plays keep command-arrival
    # order even though extraction times vary wildly.
    _play_requests[guild_id] += 1
    request = _play_requests[guild_id]

    await _show_typing(ctx)

    # Extraction runs before taking the guild's playback lock: it's the slow,
    # network-bound step, and a hung extraction must not wedge every later
    # play in the guild. It also runs before joining voice, so a failed
    # extraction never yanks the bot into (and back out of) a channel.
    try:
        info = await _extract_audio(url)
    except TimeoutError:
        log.error('Timed out extracting audio from %s', url)
        await _reply(ctx, "Timed out fetching audio for that clip. Try again in a moment.")
        return
    except Exception:
        log.exception('Error extracting audio')
        await _reply(ctx, "Couldn't fetch audio for that clip. Check the bot logs for details.")
        return

    audio_url = info.get('url')
    # `or` rather than a dict default: yt-dlp can hand back an explicit None
    title = info.get('title') or 'Unknown Title'
    if not audio_url:
        await _reply(ctx, "Could not find a playable audio stream for that video.")
        return

    # FFmpegClip requires ffmpeg to be installed and in PATH
    if await _play_source(
            ctx, lambda: FFmpegClip(audio_url, **FFMPEG_OPTS), request):
        await _reply(ctx, f"Playing: {title}")


async def play_local(ctx, paths):
    """Joins voice and plays local .dca files back to back."""
    if not await _ready_to_play(ctx):
        return

    # Horns join the same ordering as YouTube clips: claiming a request slot
    # here lets a still-extracting older clip detect that it has gone stale.
    _play_requests[ctx.guild.id] += 1

    # Like the original airhornbot, successful plays are silent in chat
    await _play_source(ctx, lambda: DCASource(*paths))


async def play_file(ctx, path):
    """Joins voice and plays one local audio file through ffmpeg."""
    if not await _ready_to_play(ctx):
        return

    # Same ordering rules as every other play command, and silent like the
    # horns. No reconnect flags: this reads a local file, not a stream.
    _play_requests[ctx.guild.id] += 1
    await _play_source(ctx, lambda: FFmpegClip(path, options='-vn'))


async def play_horn(ctx, collection, sound_name=None):
    """Plays a sound from a collection: named if given, weighted-random if not."""
    if sound_name:
        sound_name = sound_name.lower()
        if sound_name not in collection['sounds']:
            # A typo shouldn't cost them the cooldown
            ctx.command.reset_cooldown(ctx)
            options = ' '.join(f'`{name}`' for name in collection['sounds'])
            await _reply(ctx, f"Unknown sound. Try one of: {options}")
            return
        name = sound_name
    else:
        name = _pick_sound(collection)

    paths = [_sound_path(collection, name)]

    # KHALED chains into a random airhorn, exactly like the original
    chained = collection.get('chain_with')
    if chained:
        paths.append(_sound_path(chained, _pick_sound(chained)))

    # A sound file missing from the deployment would otherwise make the bot
    # join, play silence and leave. Skip what isn't there, and say so if that
    # leaves nothing to play.
    playable = [path for path in paths if os.path.isfile(path)]
    if len(playable) != len(paths):
        log.error('Missing sound file(s): %s', ', '.join(
            os.path.basename(path) for path in paths if path not in playable))
    if not playable:
        await _reply(ctx, "That sound is missing from this deployment. "
                          "Check the bot logs for details.")
        return

    await play_local(ctx, playable)


def _make_clip_command(name, url):
    """Registers a bot command that plays the given YouTube clip."""
    @bot.command(name=name, help=f"Plays the '{name}' clip.")
    @commands.cooldown(1, 3, commands.BucketType.guild)
    async def _cmd(ctx):
        await play_audio(ctx, url)
    return _cmd


def _make_custom_command(name, path):
    """Registers a bot command that plays a local audio file."""
    @bot.command(name=name, help=f"Plays the '{name}' custom sound.")
    @commands.cooldown(1, 3, commands.BucketType.guild)
    async def _cmd(ctx):
        if not os.path.isfile(path):
            log.error('Missing custom sound file: %s', path)
            await _reply(ctx, "That sound is missing from this deployment. "
                              "Check the bot logs for details.")
            return
        if path.lower().endswith('.dca'):
            # .dca is pre-encoded Opus: stream it natively like the horns
            # (ffmpeg cannot probe the raw length-prefixed DCA framing)
            await play_local(ctx, [path])
        else:
            await play_file(ctx, path)
    return _cmd


def _register_clip_commands():
    """Registers YouTube clip commands, minus those replaced by a custom file."""
    for name, url in CLIPS.items():
        if name in CUSTOM_SOUNDS:
            log.info('Custom sound overrides the %r YouTube clip', name)
            continue
        _make_clip_command(name, url)


_register_clip_commands()


def _make_horn_command(collection):
    """Registers a bot command (plus aliases) for an airhorn sound collection."""
    name, *aliases = collection['commands']

    @bot.command(name=name, aliases=aliases,
                 help=f"Plays a random '{name}' sound; pass a name to pick one.\n\n"
                      f"Sounds: {', '.join(collection['sounds'])}")
    @commands.cooldown(1, 3, commands.BucketType.guild)
    async def _cmd(ctx, sound=None):
        await play_horn(ctx, collection, sound)
    return _cmd


for _collection in SOUND_COLLECTIONS:
    _make_horn_command(_collection)


@bot.command(name='clips', aliases=['sounds'])
@commands.cooldown(1, 3, commands.BucketType.guild)
async def clips(ctx):
    """Lists the available clips and airhorn commands."""
    clip_names = ' '.join(f'`!{name}`' for name in sorted(CLIPS))
    horn_names = ' '.join(f"`!{c['commands'][0]}`" for c in SOUND_COLLECTIONS)
    # Only customs that actually registered (conflicts with built-in names are
    # skipped), and overriding customs already show up under Clips
    extra_customs = sorted(_registered_customs - set(CLIPS))
    custom_line = ''
    if extra_customs:
        custom_names = ' '.join(f'`!{name}`' for name in extra_customs)
        custom_line = f"Custom sounds: {custom_names}\n"
    await _reply(
        ctx,
        f"Clips: {clip_names}\n"
        f"{custom_line}"
        f"Airhorns: {horn_names} — add a sound name to pick one, e.g. `!airhorn truck`.\n"
        f"`!help` lists every alias and `!leave` kicks me out of voice."
    )


def _in_voice(guild):
    """Whether the bot is in a voice channel, going by Discord's own record.

    After a dropped connection the bot can be in a channel with no voice
    client left to show for it, so checking the client alone isn't enough.
    """
    return guild.voice_client is not None or (
        guild.me is not None and guild.me.voice is not None)


async def _leave_voice(guild):
    """Gets the bot out of voice, whatever state the connection is in."""
    if guild.voice_client is not None:
        await guild.voice_client.disconnect(force=True)
    if _in_voice(guild):
        await guild.change_voice_state(channel=None)


@bot.command(name='leave')
# Same cooldown as the play commands: !leave is the one way to make the bot
# drop a voice connection on demand, so it needs the same anti-churn guard.
@commands.cooldown(1, 3, commands.BucketType.guild)
async def leave(ctx):
    """Disconnects the bot from the voice channel."""
    if ctx.guild is not None and _in_voice(ctx.guild):
        await _leave_voice(ctx.guild)
        await _reply(ctx, "Disconnected.")
    else:
        await _reply(ctx, "I am not in a voice channel.")


# Custom sound names that actually became commands (conflicts excluded);
# the !clips listing advertises these rather than the raw scan results
_registered_customs = set()


def _register_custom_sounds():
    """Registers custom sound commands, skipping names already taken.

    Runs after every built-in command is defined so the conflict check sees
    them all (including aliases). CLIPS names deliberately don't conflict: a
    matching custom sound suppressed the YouTube command's registration above.
    """
    for name, path in sorted(CUSTOM_SOUNDS.items()):
        if bot.get_command(name) is not None:
            log.warning('Ignoring custom sound %r: a !%s command already exists',
                        os.path.basename(path), name)
            continue
        _make_custom_command(name, path)
        _registered_customs.add(name)


_register_custom_sounds()


@bot.event
async def on_command_error(ctx, error):
    """Reports command errors instead of dumping tracebacks to the console."""
    if isinstance(error, commands.CommandNotFound):
        return
    if isinstance(error, commands.CommandOnCooldown):
        await _reply(ctx, f"Slow down! Try again in {error.retry_after:.1f}s.")
        return
    if isinstance(error, commands.UserInputError):
        # In practice a stray quote, e.g. `!airhorn "truck`
        ctx.command.reset_cooldown(ctx)
        await _reply(ctx, "I couldn't read that command. Try it without any quotes.")
        return
    log.error('Command %s failed', ctx.command, exc_info=error)
    await _reply(ctx, "Something went wrong running that command. Check the bot logs for details.")


@bot.event
async def on_voice_state_update(member, before, after):
    """Disconnects if the bot is left alone (only bots remain) in the channel."""
    if member.bot:
        return

    voice_client = member.guild.voice_client
    if voice_client and voice_client.channel:
        members = voice_client.channel.members
        # The `members and` guard matters: this list is built from the member
        # cache, and an empty one would otherwise read as "everyone left" and
        # cut a clip short. The bot itself is always in there for real.
        if members and all(m.bot for m in members):
            await _leave_voice(member.guild)


@bot.event
async def on_guild_remove(guild):
    """Drops per-guild playback state when the bot is removed from a guild.

    Removal is the one point where no play command can be mid-flight for the
    guild, so popping the lock here can't race an active !airhorn.
    """
    _play_locks.pop(guild.id, None)
    _play_requests.pop(guild.id, None)
    _play_generation.pop(guild.id, None)


HEARTBEAT_INTERVAL = 30  # seconds
IDLE_CHECK_INTERVAL = 5  # seconds
UPTIME_PING_INTERVAL = 300  # seconds


def _is_connected():
    """Whether the bot has a live connection to Discord right now.

    is_ready() alone stays True through an outage: discord.py only clears it
    when a whole new session starts.
    """
    return bot.is_ready() and bot.ws is not None and bot.ws.open


async def _leave_when_idle(interval=IDLE_CHECK_INTERVAL):
    """Leaves any voice channel where the bot is sitting with nothing to play.

    Clips normally leave by themselves. This is the safety net for when they
    can't, such as a connection that drops just as the clip ends. A guild has
    to look idle on two checks in a row, so a normal exit is never cut off.
    """
    idle = set()
    while not bot.is_closed():
        await asyncio.sleep(interval)
        was_idle, idle = idle, set()
        if not _is_connected():
            continue  # Discord can't be told anything until it's back
        for guild in list(bot.guilds):
            lock = _play_locks.get(guild.id)
            vc = guild.voice_client
            if (not _in_voice(guild) or (lock is not None and lock.locked())
                    or (vc is not None and vc.is_playing())):
                continue
            idle.add(guild.id)
            if guild.id in was_idle:
                log.warning('Still in voice in guild %s with nothing playing; leaving', guild.id)
                try:
                    await _leave_voice(guild)
                except Exception:
                    log.exception('Could not leave voice in guild %s', guild.id)


async def _ping_uptime_monitor(url, interval=UPTIME_PING_INTERVAL):
    """Fetches `url` every few minutes while connected to Discord.

    A monitor such as healthchecks.io alerts when the pings stop, which
    covers the bot, Docker and the whole host going down alike.
    """
    def ping():
        with urllib.request.urlopen(url, timeout=5):
            pass

    while not bot.is_closed():
        connected = _is_connected()
        if connected:
            try:
                await asyncio.to_thread(ping)
            except Exception as exc:
                # The address is private and some errors quote it, so log only
                # the HTTP status or the kind of error
                log.warning('Uptime ping failed: %s',
                            getattr(exc, 'code', type(exc).__name__))
        await asyncio.sleep(interval if connected else min(interval, 15))


async def _heartbeat(path, interval=HEARTBEAT_INTERVAL):
    """Touches `path` while the bot is connected to Discord.

    Lets a container health check verify the Discord connection is actually
    up — a stale file means "process alive but not connected".
    """
    while not bot.is_closed():
        if _is_connected():
            try:
                with open(path, 'w') as f:
                    f.write(f'{time.time()}\n')
            except OSError:
                log.warning('Could not write health file %s', path)
        await asyncio.sleep(interval)


async def _main():
    """Runs the bot, shutting down cleanly on SIGINT/SIGTERM."""
    # Validated here rather than at import so importing the module (tests,
    # tooling) never requires a token.
    token = os.getenv('DISCORD_TOKEN')
    if not token:
        raise SystemExit("No DISCORD_TOKEN found in environment variables.")

    # Warn about a partial deployment at startup rather than on first use, and
    # once rather than on every Discord reconnect.
    _check_sound_files()

    loop = asyncio.get_running_loop()
    background = set()

    def _request_shutdown():
        task = asyncio.create_task(bot.close())
        # asyncio only holds a weak reference to running tasks, so an
        # unreferenced shutdown task can be garbage-collected mid-flight.
        background.add(task)
        task.add_done_callback(background.discard)

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _request_shutdown)
        except NotImplementedError:
            # Signal handlers aren't supported on Windows event loops
            pass

    tasks = [asyncio.create_task(_leave_when_idle())]
    health_file = os.getenv('HEALTH_FILE')
    if health_file:
        tasks.append(asyncio.create_task(_heartbeat(health_file)))
    ping_url = os.getenv('UPTIME_PING_URL')
    if ping_url:
        tasks.append(asyncio.create_task(_ping_uptime_monitor(ping_url)))

    try:
        async with bot:
            await bot.start(token)
    except discord.LoginFailure:
        # The default traceback here is pure noise for the one cause it ever
        # has: the token is wrong.
        raise SystemExit(
            "Discord rejected DISCORD_TOKEN. Check the token in your "
            "environment (or .env file) against the Developer Portal.") from None
    finally:
        for task in tasks:
            task.cancel()
        # Drop queued extractions so shutdown isn't waiting on work nobody
        # will hear. One already running still has to finish, but yt-dlp's
        # own socket timeout and retry limit bound how long that takes.
        _extract_pool.shutdown(wait=False, cancel_futures=True)


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s %(levelname)s %(name)s: %(message)s',
    )
    asyncio.run(_main())
