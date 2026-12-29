"""The live feed over an in-memory broker: the bars it decodes, the topics it asks for, and the one
socket the source may open. No test opens a socket."""

from __future__ import annotations

import socket
import struct
from datetime import UTC, datetime
from typing import Any

import pytest
from vector_trading.errors import CancelledError
from vector_trading.services.sources.base import Bar, StreamBar, StreamError

from vth.community_equitysi import dnse_market_data
from vth.community_equitysi.dnse_market_data import DnseSource, decode_ohlc, mqtt
from vth.community_equitysi.dnse_market_data.mqtt import MqttClient, MqttError, split_packets

START = int(datetime(2026, 11, 16, 2, 15, tzinfo=UTC).timestamp())  # 09:15 in Vietnam
TOPIC = "quotes/krx/mdds/v2/ohlc/stock/1/"


@pytest.fixture(autouse=True)
def offline(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("a test opened a socket")

    monkeypatch.setattr(socket.socket, "connect", refuse)


def ohlc_message(symbol: str, close: float, volume: int) -> bytes:
    """An update as the feed sends it: a message inside field 2 of another one."""
    body = mqtt._varint(1 << 3) + mqtt._varint(START)
    for number, value in ((2, 50.0), (3, 51.0), (4, 49.0), (5, close)):
        body += mqtt._varint(number << 3 | 5) + struct.pack("<f", value)
    body += mqtt._varint(6 << 3) + mqtt._varint(volume)
    body += mqtt._varint(7 << 3 | 2) + mqtt._varint(len(symbol)) + symbol.encode()
    outer = mqtt._varint(1 << 3) + mqtt._varint(7) + mqtt._varint(2 << 3 | 2)
    return outer + mqtt._varint(len(body)) + body


class Broker:
    """An MQTT 5 broker in memory; it publishes ``messages`` once a subscription is confirmed."""

    def __init__(self, *messages: tuple[str, bytes], connect: int = 0, topic: int = 0) -> None:
        self.messages, self.codes = messages, (connect, topic)
        self.inbox: list[bytes] = []
        self.topics: list[str] = []
        self.closed = False

    def send(self, data: bytes) -> None:
        for first, body in split_packets(data):
            if first >> 4 == mqtt.CONNECT:
                self._answer(mqtt.CONNACK, bytes([0, self.codes[0], 0]))
            elif first >> 4 == mqtt.SUBSCRIBE:
                asked = self._topics(body)
                self.topics += asked
                self._answer(mqtt.SUBACK, body[:2] + b"\x00" + bytes([self.codes[1]] * len(asked)))
                for topic, payload in self.messages:
                    self._answer(mqtt.PUBLISH, mqtt._text(topic) + b"\x00" + payload)

    def _answer(self, kind: int, body: bytes) -> None:
        self.inbox.append(mqtt._packet(kind << 4, body))

    @staticmethod
    def _topics(body: bytes) -> list[str]:
        found, i = [], 3
        while i < len(body):
            size = struct.unpack(">H", body[i : i + 2])[0]
            found.append(body[i + 2 : i + 2 + size].decode())
            i += 2 + size + 1
        return found

    def recv(self, timeout: float) -> bytes | None:
        return self.inbox.pop(0) if self.inbox else None

    def close(self) -> None:
        self.closed = True


class Cancel:
    def __init__(self, after: int) -> None:
        self.left = after

    def check(self) -> None:
        self.left -= 1
        if self.left < 0:
            raise CancelledError("stopped")


def served(monkeypatch: pytest.MonkeyPatch, broker: Broker) -> None:
    def client(uri: str, source: Any, origin: str | None = None) -> MqttClient:
        return MqttClient(uri, source=source, origin=origin, transport=lambda: broker)

    monkeypatch.setattr(dnse_market_data, "MqttClient", client)


def test_an_update_is_decoded_in_vnd_and_ends_a_minute_after_its_start() -> None:
    update = decode_ohlc(ohlc_message("FPT", 50.35, 1100), "1m", 1000.0)
    end = datetime(2026, 11, 16, 2, 16, tzinfo=UTC)
    assert update == StreamBar("FPT", "1m", Bar(end, 50000.0, 51000.0, 49000.0, 50350.0, 1100.0))
    assert decode_ohlc(b"\x08\x07", "1m") is None  # not a bar
    assert decode_ohlc(b"\xff\xff\xff", "1m") is None  # not protobuf


def test_the_stream_asks_for_each_symbol_and_yields_its_updates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    broker = Broker(
        (TOPIC + "FPT", ohlc_message("FPT", 50.5, 10)),
        (TOPIC + "FPT", ohlc_message("FPT", 50.6, 12)),
    )
    served(monkeypatch, broker)
    source = DnseSource()
    stream = source.stream(source.market("hose"), ["VNM", "FPT"], "1m", Cancel(50))
    assert [(u.symbol, u.bar.close, u.bar.volume) for u in next(stream)] == [
        ("FPT", 50500.0, 10.0),
        ("FPT", 50600.0, 12.0),
    ]
    assert broker.topics == [TOPIC + "FPT", TOPIC + "VNM"]
    with pytest.raises(CancelledError):
        next(stream)
    assert broker.closed


def test_more_than_300_symbols_use_one_topic_and_drop_the_others(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    broker = Broker(
        (TOPIC + "S001", ohlc_message("S001", 50.0, 1)),
        (TOPIC + "OTHER", ohlc_message("OTHER", 50.0, 1)),
    )
    served(monkeypatch, broker)
    source = DnseSource()
    names = [f"S{n:03d}" for n in range(301)]
    stream = source.stream(source.market("hose"), names, "1m", Cancel(50))
    assert [u.symbol for u in next(stream)] == ["S001"]
    assert broker.topics == [TOPIC + "+"]
    stream.close()


@pytest.mark.parametrize(
    ("codes", "says"),
    [({"connect": 135}, "not authorized"), ({"topic": 135}, "refused 1 topic")],
)
def test_a_refusal_of_the_broker_is_an_error(codes: dict[str, int], says: str) -> None:
    client = MqttClient("wss://feed.example", transport=lambda: Broker(**codes))

    def follow() -> None:
        client.connect()
        client.subscribe(["a/b"])

    with pytest.raises(MqttError, match=says):
        follow()


def test_the_feed_opens_only_the_socket_the_class_names(monkeypatch: pytest.MonkeyPatch) -> None:
    """Through the core's ``open_socket``, with the price board in the ``Origin`` header."""
    asked: list[tuple[Any, str, dict[str, Any]]] = []

    def refuse(source: Any, url: str, **options: Any) -> Any:
        asked.append((source, url, options))
        raise StreamError("no socket in a test")

    monkeypatch.setattr(mqtt, "open_socket", refuse)
    source = DnseSource()
    with pytest.raises(MqttError, match="no socket in a test"):
        next(source.stream(source.market("hose"), ["FPT"], "1m", None))
    [(given, url, options)] = asked
    assert given is source
    assert url == "wss://datafeed-krx.dnse.com.vn/wss"
    assert options["origin"] == "https://banggia.dnse.com.vn"
    assert options["subprotocols"] == ["mqtt"]


def test_a_feed_of_another_host_is_refused_before_a_socket_opens() -> None:
    client = MqttClient("wss://elsewhere.example/feed", source=DnseSource())
    with pytest.raises(MqttError, match=r"elsewhere\.example is not a host it names"):
        client.connect()
