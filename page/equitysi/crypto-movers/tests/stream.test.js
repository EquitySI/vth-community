"use strict";
// The connection, with a fake socket and a fake clock: nothing here touches the network.
const test = require("node:test");
const assert = require("node:assert/strict");
const { createStream, STREAM_URL, SILENCE_MS } = require("../1.0.0/main.js");

function rig(Socket) {
  const sockets = [];
  class FakeSocket {
    constructor(url) {
      this.url = url;
      this.readyState = 0;
      this.closed = false;
      sockets.push(this);
    }
    close() {
      this.readyState = 3;
      this.closed = true;
    }
    open() {
      this.readyState = 1;
      this.onopen();
    }
    message(data) {
      this.onmessage({ data });
    }
    drop() {
      this.readyState = 3;
      this.onclose();
    }
  }
  const timers = [];
  let nextId = 1;
  const statuses = [];
  const batches = [];
  const stream = createStream({
    url: STREAM_URL,
    WebSocket: Socket ?? FakeSocket,
    setTimeout: (fn, ms) => {
      const timer = { id: nextId++, fn, ms };
      timers.push(timer);
      return timer.id;
    },
    clearTimeout: (id) => {
      const at = timers.findIndex((t) => t.id === id);
      if (at >= 0) timers.splice(at, 1);
    },
    random: () => 0.5,
    now: () => 1000,
    onStatus: (s) => statuses.push(s),
    onPairs: (pairs, at) => batches.push({ pairs, at }),
  });
  // A retry runs the stream's `open`; the other timer is the silence watchdog.
  const retries = () => timers.filter((t) => t.fn.name === "open");
  const fire = () => {
    const timer = retries()[0];
    timers.splice(timers.indexOf(timer), 1);
    timer.fn();
  };
  return { stream, sockets, timers, statuses, batches, fire, retries };
}

const message = (tickers) => JSON.stringify(tickers.map(([s, c, o]) => ({ e: "24hrMiniTicker", E: 1, s, c: String(c), o: String(o), h: String(c), l: String(o), v: "10", q: "1000" })));

test("connects once to the stream address, says it is connecting, and passes the USDT pairs of each message on", () => {
  const r = rig();
  r.stream.start();
  r.stream.start();
  assert.equal(r.sockets.length, 1);
  assert.equal(r.sockets[0].url, STREAM_URL);
  assert.equal(r.statuses.at(-1).state, "running");
  r.sockets[0].open();
  r.sockets[0].message(message([["BTCUSDT", 101, 100], ["ETHBTC", 1, 1]]));
  r.sockets[0].message("not json");
  r.sockets[0].message(JSON.stringify({ result: null }));
  assert.equal(r.batches.length, 1);
  assert.deepEqual(r.batches[0].pairs.map((p) => p.symbol), ["BTCUSDT"]);
  assert.equal(r.statuses.at(-1).detail, "Live: Binance spot USDT pairs, 24 h.");
});

test("a lost stream is disconnected and retried with back-off: 1 s, 2 s, 4 s ... 30 s", () => {
  const r = rig();
  r.stream.start();
  const waits = [];
  for (let i = 0; i < 8; i += 1) {
    r.sockets.at(-1).drop();
    assert.equal(r.statuses.at(-1).state, "disconnected");
    assert.match(r.statuses.at(-1).detail, /Retrying in \d+ s \(attempt \d+\)/);
    assert.equal(r.retries().length, 1, "one retry is scheduled");
    waits.push(r.retries()[0].ms);
    r.fire();
  }
  assert.deepEqual(waits, [1000, 2000, 4000, 8000, 16000, 30000, 30000, 30000]);
  assert.equal(r.sockets.length, 9);
});

test("the first message after a connection resets the back-off", () => {
  const r = rig();
  r.stream.start();
  r.sockets[0].drop();
  r.fire();
  r.sockets[1].drop();
  assert.equal(r.retries()[0].ms, 2000);
  r.fire();
  r.sockets[2].open();
  r.sockets[2].message(message([["BTCUSDT", 1, 1]]));
  r.sockets[2].drop();
  assert.equal(r.retries()[0].ms, 1000);
});

test("an error and the close that follows it schedule one retry, not two", () => {
  const r = rig();
  r.stream.start();
  const { onerror, onclose } = r.sockets[0];
  onerror();
  onclose();
  assert.equal(r.retries().length, 1);
});

test("an open stream that goes silent for 30 s is treated as lost", () => {
  const r = rig();
  r.stream.start();
  r.sockets[0].open();
  const silence = r.timers.find((t) => t.fn.name !== "open");
  assert.equal(silence.ms, SILENCE_MS);
  assert.ok(silence);
  silence.fn();
  assert.equal(r.statuses.at(-1).state, "disconnected");
  assert.match(r.statuses.at(-1).detail, /went silent/);
  assert.ok(r.sockets[0].closed);
});

test("a socket that cannot be made (the page's policy refused it) is a lost connection, retried", () => {
  const r = rig(class {
    constructor() {
      throw new Error("refused by the policy");
    }
  });
  r.stream.start();
  assert.equal(r.statuses.at(-1).state, "disconnected");
  assert.match(r.statuses.at(-1).detail, /Could not open/);
  assert.equal(r.retries().length, 1);
});

test("retryNow connects at once and cancels the wait; close() stops for good", () => {
  const r = rig();
  r.stream.start();
  r.sockets[0].drop();
  r.fire();
  r.sockets[1].drop();
  r.stream.retryNow();
  assert.equal(r.retries().length, 0);
  assert.equal(r.sockets.length, 3);
  r.sockets[2].drop();
  assert.equal(r.retries()[0].ms, 1000, "back-off starts again");
  r.stream.close();
  assert.equal(r.timers.length, 0);
  r.stream.retryNow();
  r.stream.start();
  assert.equal(r.sockets.length, 3);
});
