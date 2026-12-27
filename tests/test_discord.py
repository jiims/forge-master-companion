"""Against a server on this computer that answers the way Discord documents it."""

from __future__ import annotations

import json
import re
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from forge_master import discord
from forge_master.discord import DiscordError, Field, Note, is_address, post

ADDRESS = "https://discord.com/api/webhooks/123456789012345678/aB-c_D3"


@pytest.mark.parametrize("text, fits", [
    (ADDRESS, True), (f" {ADDRESS}\n", True), (ADDRESS.replace("discord.com", "discordapp.com"), True),
    (ADDRESS.replace("api/", "api/v10/"), True), (ADDRESS.replace("https://", "https://ptb."), True),
    ("", False), (ADDRESS.replace("https", "http"), False), (ADDRESS + "/slack", False),
    (ADDRESS.replace("discord.com", "discord.com.example.org"), False), ("https://discord.gg/abc", False),
])
def test_only_addresses_of_discord_are_taken(text, fits):
    assert is_address(text) is fits


@pytest.fixture
def server(monkeypatch):
    got, answers = [], []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            got.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            status, body = answers.pop(0)
            self.send_response(status)
            self.end_headers()
            if body:
                self.wfile.write(json.dumps(body).encode())

        def log_message(self, *_): ...

    web = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setattr(discord, "ADDRESS", re.compile(r"http://127\.0\.0\.1:\d+/\w+"))
    yield f"http://127.0.0.1:{web.server_port}/hook", got, answers
    web.shutdown()


def test_a_message(server):
    address, got, answers = server
    answers.append((204, None))
    post(address, [
        Note("The helper is stuck", "@everyone " + "x" * 5000, 0xFF0000, (Field("Why", "y" * 2000),), "Helper 1"),
        Note("Only a title", "", 0),
    ])
    embed, short = got[0]["embeds"]
    assert short == {"title": "Only a title", "color": 0}
    assert embed["color"] == 0xFF0000 and embed["footer"] == {"text": "Helper 1"}
    assert datetime.fromisoformat(embed["timestamp"]).tzinfo is not None
    assert len(embed["fields"][0]["value"]) <= 1024
    assert embed["title"] == "The helper is stuck" and len(embed["description"]) == 4000
    assert got[0]["allowed_mentions"] == {"parse": []}


def test_it_waits_when_discord_asks_for_it(server):
    address, got, answers = server
    answers += [(429, {"retry_after": 0.05}), (204, None)]
    post(address, [Note("a", "b", 0)])
    assert len(got) == 2


@pytest.mark.parametrize("status, key", [(404, "discord_gone"), (500, "discord_refused"), (400, "discord_refused")])
def test_a_refusal(server, status, key):
    address, _, answers = server
    answers.append((status, None))
    with pytest.raises(DiscordError) as caught:
        post(address, [Note("a", "b", 0)])
    assert caught.value.key == key


def test_without_a_connection_the_address_stays_secret(monkeypatch):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setattr(discord, "ADDRESS", re.compile(r".+"))
    with pytest.raises(DiscordError) as caught:
        post("http://127.0.0.1:9/secret", [Note("a", "b", 0)])
    assert caught.value.key == "discord_no_connection"
    assert caught.value.__suppress_context__ and "secret" not in str(caught.value)
