"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const { createStream, STREAM_URL } = require("../src/main.js");

// A fake socket and a fake clock: nothing here touches the network.
function rig() {
  const sockets = [];
  class FakeSocket {
    constructor(url) {
      this.url = url;
      this.readyState = 0;
      this.sent = [];
      sockets.push(this);
    }
    send(data) {
      this.sent.push(JSON.parse(data));
    }
    close() {
      this.readyState = 3;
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
  const ticks = [];
  const stream = createStream({
    url: STREAM_URL,
    WebSocket: FakeSocket,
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
    onStatus: (s) => statuses.push(s),
    onTick: (t) => ticks.push(t),
  });
  const fire = () => timers.shift().fn();
  return { stream, sockets, timers, statuses, ticks, fire };
}

const pricing = (id, price) => {
  const float = Buffer.alloc(4);
  float.writeFloatLE(price);
  const bytes = [0x0a, id.length, ...Buffer.from(id), 0x15, ...float];
  return JSON.stringify({ type: "pricing", message: Buffer.from(bytes).toString("base64") });
};

test("connects only when a symbol is typed, and subscribes to that symbol only", () => {
  const r = rig();
  assert.equal(r.sockets.length, 0, "no socket before a symbol");
  r.stream.setSymbol("AAPL");
  assert.equal(r.sockets.length, 1);
  assert.equal(r.sockets[0].url, STREAM_URL);
  r.sockets[0].open();
  assert.deepEqual(r.sockets[0].sent, [{ subscribe: ["AAPL"] }]);
});

test("a symbol change on an open socket unsubscribes the old one and subscribes the new one", () => {
  const r = rig();
  r.stream.setSymbol("AAPL");
  r.sockets[0].open();
  r.stream.setSymbol("BTC-USD");
  assert.equal(r.sockets.length, 1);
  assert.deepEqual(r.sockets[0].sent, [{ subscribe: ["AAPL"] }, { unsubscribe: ["AAPL"] }, { subscribe: ["BTC-USD"] }]);
});

test("a symbol typed while the socket is still connecting is the one subscribed when it opens", () => {
  const r = rig();
  r.stream.setSymbol("AAPL");
  r.stream.setSymbol("MSFT");
  assert.equal(r.sockets.length, 1);
  r.sockets[0].open();
  assert.deepEqual(r.sockets[0].sent, [{ subscribe: ["MSFT"] }]);
});

test("passes on the ticks of the symbol and drops the ticks of other symbols and other messages", () => {
  const r = rig();
  r.stream.setSymbol("AAPL");
  r.sockets[0].open();
  r.sockets[0].message(pricing("MSFT", 410));
  r.sockets[0].message("garbage");
  r.sockets[0].message(pricing("aapl", 189.5));
  assert.equal(r.ticks.length, 1);
  assert.equal(r.ticks[0].price, 189.5);
  assert.equal(r.statuses.at(-1).state, "running");
});

test("a lost connection is reported as disconnected and retried with back-off: 1 s, 2 s, 4 s ... 30 s", () => {
  const r = rig();
  r.stream.setSymbol("AAPL");
  const waits = [];
  for (let i = 0; i < 8; i += 1) {
    r.sockets.at(-1).drop();
    assert.equal(r.statuses.at(-1).state, "disconnected");
    assert.match(r.statuses.at(-1).detail, /Retrying in \d+ s \(attempt \d+\)/);
    assert.equal(r.timers.length, 1, "one retry is scheduled");
    waits.push(r.timers[0].ms);
    r.fire();
  }
  assert.deepEqual(waits, [1000, 2000, 4000, 8000, 16000, 30000, 30000, 30000]);
  assert.equal(r.sockets.length, 9);
});

test("the first message after a connection resets the back-off", () => {
  const r = rig();
  r.stream.setSymbol("AAPL");
  r.sockets[0].drop();
  r.fire();
  r.sockets[1].drop();
  assert.equal(r.timers[0].ms, 2000);
  r.fire();
  r.sockets[2].open();
  r.sockets[2].message(pricing("AAPL", 1));
  r.sockets[2].drop();
  assert.equal(r.timers[0].ms, 1000);
});

test("an error and the close that follows it schedule one retry, not two", () => {
  const r = rig();
  r.stream.setSymbol("AAPL");
  const socket = r.sockets[0];
  const onerror = socket.onerror;
  const onclose = socket.onclose;
  onerror();
  onclose();
  assert.equal(r.timers.length, 1);
});

test("retryNow connects at once and cancels the wait", () => {
  const r = rig();
  r.stream.setSymbol("AAPL");
  r.sockets[0].drop();
  r.fire();
  r.sockets[1].drop();
  assert.equal(r.timers.length, 1);
  r.stream.retryNow();
  assert.equal(r.timers.length, 0);
  assert.equal(r.sockets.length, 3);
  r.sockets[2].open();
  assert.deepEqual(r.sockets[2].sent, [{ subscribe: ["AAPL"] }]);
  r.sockets[2].drop();
  assert.equal(r.timers[0].ms, 1000, "back-off starts again");
});

test("a socket that cannot be created is a lost connection", () => {
  const timers = [];
  const statuses = [];
  const stream = createStream({
    url: STREAM_URL,
    WebSocket: class {
      constructor() {
        throw new Error("blocked");
      }
    },
    setTimeout: (fn, ms) => timers.push({ fn, ms }),
    clearTimeout: () => {},
    random: () => 0.5,
    onStatus: (s) => statuses.push(s),
    onTick: () => {},
  });
  stream.setSymbol("AAPL");
  assert.equal(statuses.at(-1).state, "disconnected");
  assert.equal(timers.length, 1);
});

test("clearing the symbol closes the socket and stops retrying; close() stops for good", () => {
  const r = rig();
  r.stream.setSymbol("AAPL");
  r.sockets[0].open();
  r.stream.setSymbol(null);
  assert.equal(r.sockets[0].readyState, 3);
  assert.equal(r.timers.length, 0);
  r.stream.setSymbol("AAPL");
  r.sockets[1].drop();
  assert.equal(r.timers.length, 1);
  r.stream.close();
  assert.equal(r.timers.length, 0);
  r.stream.retryNow();
  assert.equal(r.sockets.length, 2);
});
