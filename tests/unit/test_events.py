"""Tests de la diffusion temps réel (Redis pub/sub simulé)."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import MagicMock

from dreams.services import events


def test_event_payload_marks_final():
    assert events.event_payload("done", "Terminé", 100)["final"] is True
    assert events.event_payload("analyzing", "Analyse", 55)["final"] is False


def test_format_sse():
    assert events.format_sse({"a": 1}) == 'data: {"a": 1}\n\n'
    assert events.format_sse(comment="ping") == ": ping\n\n"


def test_publish_without_url_is_noop():
    assert events.publish("", 1, {}) is False


def test_publish_uses_dream_channel(monkeypatch):
    client = MagicMock()
    monkeypatch.setattr(events, "_client", client)
    assert events.publish("redis://x/2", 7, {"status": "done"}) is True
    channel, data = client.publish.call_args.args
    assert channel == "reves:dream:7"
    assert json.loads(data) == {"status": "done"}


def test_publish_never_raises(monkeypatch):
    client = MagicMock()
    client.publish.side_effect = ConnectionError("down")
    monkeypatch.setattr(events, "_client", client)
    assert events.publish("redis://x/2", 7, {}) is False


async def _collect(generator):
    return [chunk async for chunk in generator]


def test_stream_final_state_does_not_touch_redis():
    initial = events.event_payload("done", "Terminé", 100)
    chunks = asyncio.run(_collect(events.stream_events("redis://x/2", 1, initial)))
    assert chunks[0].startswith("retry:")
    assert json.loads(chunks[1][6:])["final"] is True


class FakePubSub:
    def __init__(self, messages):
        self.messages = list(messages)
        self.subscribed = []
        self.closed = False

    async def subscribe(self, channel):
        self.subscribed.append(channel)

    async def unsubscribe(self, channel):
        pass

    async def get_message(self, ignore_subscribe_messages, timeout):
        return self.messages.pop(0) if self.messages else None

    async def aclose(self):
        self.closed = True


def test_stream_relays_events_until_final():
    pubsub = FakePubSub(
        [
            None,  # keep-alive
            {"data": json.dumps(events.event_payload("imaging", "Image", 80)).encode()},
            {"data": json.dumps(events.event_payload("done", "Terminé", 100))},
        ]
    )

    class FakeRedis:
        async def aclose(self):
            pass

        def pubsub(self):
            return pubsub

    module = SimpleNamespace(Redis=SimpleNamespace(from_url=lambda url: FakeRedis()))
    initial = events.event_payload("analyzing", "Analyse", 55)
    chunks = asyncio.run(
        _collect(events.stream_events("redis://x/2", 3, initial, redis_module=module))
    )
    assert pubsub.subscribed == ["reves:dream:3"]
    assert chunks[2] == ": keep-alive\n\n"
    assert '"imaging"' in chunks[3]
    assert '"final": true' in chunks[4]
    assert pubsub.closed
