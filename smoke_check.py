"""Checks the parts of the bot that the unit tests replace with stand-ins.

test_bot_logic.py mocks discord.py and yt-dlp, so it keeps passing when a real
voice library is missing or a command registers under the wrong name. This
loads the real things instead. It needs no token and never contacts Discord or
YouTube. CI runs it inside the freshly built image before publishing:

    docker run --rm --network none skill-issue-bot python smoke_check.py
"""
import asyncio
import http.server
import io
import threading
import unittest
import wave
from unittest.mock import MagicMock

import davey
import discord
import yt_dlp

import app

# What people type in Discord. Spelled out rather than read from app.py, so
# that renaming or dropping one by accident fails here.
COMMANDS = {
    'airhorn': set(),
    'anotha': {'anothaone'},
    'johncena': {'cena'},
    'ethan': {'eb', 'ethanbradberry', 'h3h3'},
    'stan': {'stanislav'},
    'birthday': {'bday'},
    'wowthatscool': {'wtc'},
    'skill': set(),
    'ded': set(),
    'clips': {'sounds'},
    'leave': set(),
}


def _wav_bytes(seconds=1):
    out = io.BytesIO()
    with wave.open(out, 'wb') as f:
        f.setnchannels(2)
        f.setsampwidth(2)
        f.setframerate(48000)
        f.writeframes(b'\x01\x00' * 2 * 48000 * seconds)
    return out.getvalue()


class _ClipHandler(http.server.BaseHTTPRequestHandler):
    """Serves one short clip at /clip.wav and 404s everything else."""

    clip = _wav_bytes()

    def do_GET(self):
        found = self.path == '/clip.wav'
        self.send_response(200 if found else 404)
        self.send_header('Content-Length', str(len(self.clip) if found else 0))
        self.end_headers()
        if found:
            self.wfile.write(self.clip)

    def log_message(self, *args):
        pass


class SmokeCheck(unittest.TestCase):
    def test_commands_answer_to_the_expected_names(self):
        for name, aliases in COMMANDS.items():
            with self.subTest(command=name):
                command = app.bot.get_command(name)
                self.assertIsNotNone(command)
                self.assertEqual(command.name, name)
                self.assertEqual(set(command.aliases), aliases)

    def test_commands_have_a_three_second_cooldown(self):
        for name in COMMANDS:
            with self.subTest(command=name):
                cooldown = app.bot.get_command(name).cooldown
                self.assertEqual((cooldown.rate, cooldown.per), (1, 3))

    def test_bot_can_read_commands_and_see_voice(self):
        self.assertEqual(app.bot.command_prefix, '!')
        for intent in ('guilds', 'guild_messages', 'message_content', 'voice_states'):
            with self.subTest(intent=intent):
                self.assertTrue(getattr(app.bot.intents, intent))

    def test_voice_libraries_load(self):
        async def make_voice_client():
            client = MagicMock()
            client._connection.loop = asyncio.get_running_loop()
            # Raises if PyNaCl or davey is missing, as every join would
            discord.VoiceClient(client, MagicMock())

        asyncio.run(make_voice_client())
        discord.opus.Encoder()  # needs the system's libopus
        session = davey.DaveSession(davey.DAVE_PROTOCOL_VERSION, 1, 2)
        self.assertTrue(session.get_serialized_key_package())

    def test_ytdlp_accepts_the_options_and_asks_for_audio(self):
        self.assertTrue(app.YDL_OPTS['format'].startswith('bestaudio'))
        with yt_dlp.YoutubeDL(app.YDL_OPTS):
            pass

    def test_ffmpeg_streams_with_the_real_options(self):
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), _ClipHandler)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f'http://127.0.0.1:{server.server_port}'

        clip = app.FFmpegClip(f'{base}/clip.wav', **app.FFMPEG_OPTS)
        self.addCleanup(clip.cleanup)
        frames = 0
        while clip.read():
            frames += 1
        self.assertGreaterEqual(frames, 49)  # 1 second of 20ms frames

        dead = app.FFmpegClip(f'{base}/gone.wav', **app.FFMPEG_OPTS)
        self.addCleanup(dead.cleanup)
        with self.assertRaises(RuntimeError):
            dead.read()


if __name__ == '__main__':
    unittest.main(verbosity=2)
