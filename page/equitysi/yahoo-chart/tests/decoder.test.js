"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const { decodeTick, parseMessage, normalizeSymbol, intervalMs, barsFromColumns, mergeBars, applyTick, backoffMs } = require("../src/main.js");
const { FIXED_TICK } = require("./fixtures/tick.js");

// A small protobuf writer for PricingData, so that a test can build the bytes Yahoo sends.
const varint = (n) => {
  let value = BigInt(n);
  const out = [];
  do {
    let byte = Number(value & 0x7fn);
    value >>= 7n;
    if (value > 0n) byte |= 0x80;
    out.push(byte);
  } while (value > 0n);
  return out;
};
const zig = (n) => varint(n >= 0 ? BigInt(n) * 2n : BigInt(-n) * 2n - 1n);
const text = (field, s) => [...varint(field << 3 | 2), ...varint(Buffer.byteLength(s)), ...Buffer.from(s)];
const float = (field, x) => {
  const b = Buffer.alloc(4);
  b.writeFloatLE(x);
  return [...varint(field << 3 | 5), ...b];
};
const sint = (field, n) => [...varint(field << 3), ...zig(n)];
const b64 = (bytes) => Buffer.from(bytes).toString("base64");

const MS = 1700000000000;

test("decodes the id, price, time, volume and change of a tick", () => {
  const message = b64([...text(1, "AAPL"), ...float(2, 189.3), ...sint(3, MS), ...text(4, "USD"), ...float(8, -0.5), ...sint(9, 52000000), ...float(12, -0.95)]);
  assert.deepEqual(decodeTick(message, 5), { id: "AAPL", price: 189.3, time: MS, dayVolume: 52000000, change: -0.95, changePercent: -0.5 });
});

test("decodes a fixed message (bytes written once, kept here)", () => {
  // id=BTC-USD price=43250.5 time=1700000000123 dayVolume=1234 (tests/fixtures/tick.js)
  const tick = decodeTick(FIXED_TICK, 5);
  assert.equal(tick.id, "BTC-USD");
  assert.equal(tick.price, 43250.5);
  assert.equal(tick.time, 1700000000123);
  assert.equal(tick.dayVolume, 1234);
});

test("skips unknown fields of every wire type", () => {
  const unknown = [...varint(40 << 3), 5, ...varint(41 << 3 | 1), 1, 2, 3, 4, 5, 6, 7, 8, ...text(42, "x")];
  const tick = decodeTick(b64([...text(1, "MSFT"), ...unknown, ...float(2, 410.25), ...sint(3, MS)]), 5);
  assert.equal(tick.id, "MSFT");
  assert.equal(tick.price, 410.25);
});

test("a time in seconds is read as seconds, and no time uses the receive time", () => {
  assert.equal(decodeTick(b64([...text(1, "A"), ...float(2, 1), ...sint(3, 1700000000)]), 5).time, 1700000000000);
  assert.equal(decodeTick(b64([...text(1, "A"), ...float(2, 1)]), 777).time, 777);
});

test("refuses what is not a usable tick", () => {
  const good = [...text(1, "AAPL"), ...float(2, 189.3)];
  assert.notEqual(decodeTick(b64(good)), null);
  assert.equal(decodeTick(b64([...text(1, "AAPL")])), null, "no price");
  assert.equal(decodeTick(b64([...float(2, 189.3)])), null, "no id");
  assert.equal(decodeTick(b64([...text(1, "AAPL"), ...float(2, 0)])), null, "zero price");
  assert.equal(decodeTick(b64([...text(1, "AAPL"), ...float(2, -3)])), null, "negative price");
  assert.equal(decodeTick(b64([...text(1, "AAPL"), ...float(2, NaN)])), null, "NaN price");
  assert.equal(decodeTick(b64([...text(1, "AAPL"), ...float(2, Infinity)])), null, "infinite price");
});

test("a cut-off or malformed message is null, never an exception", () => {
  const whole = [...text(1, "AAPL"), ...float(2, 189.3), ...sint(3, MS)];
  for (let cut = 1; cut < whole.length; cut += 1) {
    const result = decodeTick(b64(whole.slice(0, cut)));
    // A cut at a field boundary is a shorter valid message (no price gives null); every other cut must be null too.
    assert.ok(result === null || (result.id === "AAPL" && result.price === 189.3), `cut at ${cut}`);
  }
  assert.equal(decodeTick(b64([0x0a, 0x7f, 0x41])), null, "a length longer than the message");
  assert.equal(decodeTick(b64(new Array(12).fill(0xff))), null, "a varint of 12 bytes");
  assert.equal(decodeTick(b64([0x0b, 0x00])), null, "a group wire type");
  assert.equal(decodeTick(b64([0x00, 0x01])), null, "field number 0");
});

test("refuses text that is not base64, or is too long", () => {
  for (const bad of [null, undefined, 5, "", "not base64!", "CgRBQVBM\n", "A".repeat(20000)]) assert.equal(decodeTick(bad), null);
});

test("parseMessage reads a pricing message and nothing else", () => {
  const message = b64([...text(1, "AAPL"), ...float(2, 189.3), ...sint(3, MS)]);
  assert.equal(parseMessage(JSON.stringify({ type: "pricing", message })).price, 189.3);
  assert.equal(parseMessage(JSON.stringify({ type: "other", message })), null);
  assert.equal(parseMessage(JSON.stringify({ type: "pricing", message: 5 })), null);
  assert.equal(parseMessage(JSON.stringify({ type: "pricing" })), null);
  assert.equal(parseMessage("{not json"), null);
  assert.equal(parseMessage("null"), null);
  assert.equal(parseMessage(new ArrayBuffer(4)), null);
  assert.equal(parseMessage("x".repeat(20000)), null);
});

test("normalizeSymbol keeps Yahoo symbols and refuses anything else", () => {
  for (const [typed, symbol] of [["aapl", "AAPL"], [" btc-usd ", "BTC-USD"], ["^gspc", "^GSPC"], ["eurusd=x", "EURUSD=X"], ["0700.hk", "0700.HK"]]) {
    assert.equal(normalizeSymbol(typed), symbol);
  }
  for (const bad of ["", "   ", "AA PL", "A,B", 'AAPL"]}', "a".repeat(21), "-A", "<x>", null, undefined, "AAPL\n{}"]) assert.equal(normalizeSymbol(bad), null, String(bad));
});

test("intervalMs", () => {
  assert.equal(intervalMs("1m"), 60000);
  assert.equal(intervalMs("5m"), 300000);
  assert.equal(intervalMs("1h"), 3600000);
  assert.equal(intervalMs("1d"), 86400000);
  for (const odd of ["", "x", "0m", "1s", undefined, null]) assert.equal(intervalMs(odd), 60000);
});

test("barsFromColumns reads the columns of vth.market.history, oldest first, and drops bad rows", () => {
  const bars = barsFromColumns({
    datetime: ["2025-01-01T00:02:00Z", "2025-01-01T00:01:00Z", "bad", "2025-01-01T00:03:00Z"],
    symbol: ["A", "A", "A", "A"],
    open: [2, 1, 1, null],
    high: [3, 2, 1, 1],
    low: [1, 1, 1, 1],
    close: [2.5, 1.5, 1, 1],
    volume: [20, 10, 1, 1],
  });
  assert.deepEqual(bars.map((b) => [b.t, b.o, b.c, b.v]), [[Date.parse("2025-01-01T00:01:00Z"), 1, 1.5, 10], [Date.parse("2025-01-01T00:02:00Z"), 2, 2.5, 20]]);
  assert.deepEqual(barsFromColumns(null), []);
  assert.deepEqual(barsFromColumns({}), []);
});

test("applyTick grows the last bar, starts the next one, and ignores a late tick", () => {
  const minute = 60000;
  const start = Date.parse("2025-01-01T00:00:00Z");
  const bars = [{ t: start + minute, o: 10, h: 11, l: 9, c: 10, v: 5 }];
  assert.equal(applyTick(bars, { price: 12, time: start + 30000 }, minute, 3), true);
  assert.deepEqual(bars[0], { t: start + minute, o: 10, h: 12, l: 9, c: 12, v: 8 });
  assert.equal(applyTick(bars, { price: 8, time: start + 59000 }, minute), true);
  assert.deepEqual([bars[0].h, bars[0].l, bars[0].c], [12, 8, 8]);
  assert.equal(applyTick(bars, { price: 9, time: start + 61000 }, minute, 2), true);
  assert.equal(bars.length, 2);
  assert.deepEqual(bars[1], { t: start + 2 * minute, o: 9, h: 9, l: 9, c: 9, v: 2 });
  assert.equal(applyTick(bars, { price: 1, time: start + 10000 }, minute), false, "late tick");
  assert.equal(bars.length, 2);
});

test("applyTick keeps the grid of the history (a daily bar that ends at 15:00 UTC)", () => {
  const day = 86400000;
  const end = Date.parse("2025-01-02T15:00:00Z");
  const bars = [{ t: end, o: 1, h: 1, l: 1, c: 1, v: 0 }];
  applyTick(bars, { price: 2, time: Date.parse("2025-01-02T10:00:00Z") }, day);
  assert.equal(bars.length, 1);
  applyTick(bars, { price: 3, time: Date.parse("2025-01-02T16:00:00Z") }, day);
  assert.equal(bars.length, 2);
  assert.equal(bars[1].t, end + day);
});

test("applyTick on no bars uses the grid of the clock, and the list is capped", () => {
  const bars = [];
  applyTick(bars, { price: 5, time: 125000 }, 60000);
  assert.equal(bars[0].t, 180000);
  const many = Array.from({ length: 5000 }, (_, i) => ({ t: (i + 1) * 60000, o: 1, h: 1, l: 1, c: 1, v: 0 }));
  applyTick(many, { price: 2, time: 5000 * 60000 + 1 }, 60000);
  assert.equal(many.length, 5000);
  assert.equal(many[4999].c, 2);
});

test("mergeBars combines a history with the bars the stream built while it loaded", () => {
  const history = [{ t: 60000, o: 1, h: 2, l: 1, c: 2, v: 10 }, { t: 120000, o: 2, h: 3, l: 2, c: 3, v: 10 }];
  const live = [{ t: 120000, o: 3, h: 5, l: 3, c: 4, v: 1 }, { t: 180000, o: 4, h: 4, l: 4, c: 4, v: 0 }];
  const merged = mergeBars(history, live);
  assert.deepEqual(merged.map((b) => b.t), [60000, 120000, 180000]);
  assert.deepEqual(merged[1], { t: 120000, o: 2, h: 5, l: 2, c: 4, v: 10 });
});

test("backoffMs doubles from 1 s to a cap of 30 s, with at most 20 % jitter", () => {
  const middle = () => 0.5;
  assert.deepEqual([0, 1, 2, 3, 4, 5, 6, 20].map((n) => backoffMs(n, middle)), [1000, 2000, 4000, 8000, 16000, 30000, 30000, 30000]);
  assert.equal(backoffMs(2, () => 0), 3200);
  assert.equal(backoffMs(2, () => 1), 4800);
  assert.equal(backoffMs(9, () => 1), 30000);
  for (let i = 0; i < 200; i += 1) {
    const wait = backoffMs(3);
    assert.ok(wait >= 6400 && wait <= 9600, String(wait));
  }
});
