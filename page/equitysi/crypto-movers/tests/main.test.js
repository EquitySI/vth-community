"use strict";
// The pure half of main.js, with node's own test runner.
const test = require("node:test");
const assert = require("node:assert/strict");
const m = require("../1.0.0/main.js");

const ticker = (s, c, o, q = "1000") => ({ e: "24hrMiniTicker", E: 1797304243018, s, c: String(c), o: String(o), h: String(Math.max(c, o)), l: String(Math.min(c, o)), v: "10", q: String(q) });

test("only spot USDT pairs count", () => {
  for (const s of ["BTCUSDT", "1000SATSUSDT", "ETHUSDT", "WUSDT"]) assert.ok(m.isSpotUsdt(s), s);
  for (const s of ["USDT", "BTCUSDC", "USDTTRY", "ETHBTC", "btcusdt", "", null]) assert.ok(!m.isSpotUsdt(s), String(s));
});

test("a mini-ticker becomes a pair with its 24 h change; anything else is dropped", () => {
  const pair = m.pairOf(ticker("BTCUSDT", 45350.78, 47566.42, "1154945856.7"));
  assert.equal(pair.symbol, "BTCUSDT");
  assert.equal(pair.price, 45350.78);
  assert.ok(Math.abs(pair.change - (45350.78 - 47566.42) / 47566.42) < 1e-12);
  assert.equal(pair.quote_volume, 1154945856.7);
  assert.equal(m.pairOf({ ...ticker("BTCUSDT", 1, 1), e: "trade" }), null);
  assert.equal(m.pairOf(ticker("BTCUSDT", 1, 0)), null, "an open of 0 has no change");
  assert.equal(m.pairOf(ticker("BTCUSDT", "x", 1)), null);
  assert.equal(m.pairOf(null), null);
});

test("parseMessage reads an array of mini-tickers and nothing else", () => {
  assert.deepEqual(m.parseMessage(JSON.stringify([ticker("AUSDT", 2, 1), ticker("ABTC", 2, 1)])).map((p) => p.symbol), ["AUSDT"]);
  assert.equal(m.parseMessage("{not json"), null);
  assert.equal(m.parseMessage(JSON.stringify({ e: "24hrMiniTicker" })), null);
  assert.equal(m.parseMessage(5), null);
  assert.deepEqual(m.parseMessage("[]"), []);
});

test("a message only updates the pairs it names; the others are kept", () => {
  const map = new Map();
  m.mergePairs(map, m.parseMessage(JSON.stringify([ticker("AUSDT", 2, 1), ticker("BUSDT", 1, 2)])));
  m.mergePairs(map, m.parseMessage(JSON.stringify([ticker("AUSDT", 3, 1)])));
  assert.equal(map.size, 2);
  assert.equal(map.get("AUSDT").price, 3);
  assert.equal(map.get("BUSDT").price, 1);
});

test("movers: 20 gainers by gain, 20 losers by loss, 20 most active by value; a flat pair is in neither list", () => {
  const pairs = [];
  for (let n = 1; n <= 30; n += 1) pairs.push(m.pairOf(ticker(`G${n}USDT`, 100 + n, 100, n * 10)));
  for (let n = 1; n <= 25; n += 1) pairs.push(m.pairOf(ticker(`L${n}USDT`, 100 - n, 100, n)));
  pairs.push(m.pairOf(ticker("FLATUSDT", 100, 100, 1e9)));
  const movers = m.moversOf(pairs);
  assert.equal(movers.gainers.length, 20);
  assert.equal(movers.gainers[0].symbol, "G30USDT");
  assert.ok(movers.gainers.every((p) => p.change > 0));
  assert.equal(movers.losers.length, 20);
  assert.equal(movers.losers[0].symbol, "L25USDT");
  assert.ok(movers.losers.every((p) => p.change < 0));
  assert.equal(movers.active.length, 20);
  assert.equal(movers.active[0].symbol, "FLATUSDT");
  assert.deepEqual(m.moversOf([]), { gainers: [], losers: [], active: [] });
});

test("words: the base of a pair, a price, a change with its arrow, a value, the hover text", () => {
  assert.equal(m.baseOf("BTCUSDT"), "BTC");
  assert.equal(m.baseOf("USDT"), "USDT");
  assert.equal(m.formatPrice(45350.78), "45,350.78");
  assert.equal(m.formatPrice(1.23456), "1.235");
  assert.equal(m.formatPrice(0.0001234), "0.00012340");
  assert.equal(m.formatChange(0.1234), "▲ +12.34 %");
  assert.equal(m.formatChange(-0.05), "▼ -5.00 %");
  assert.equal(m.formatValue(1154945856.7), "1.2B");
  assert.match(m.pairText(m.pairOf(ticker("BTCUSDT", 101, 100))), /^BTCUSDT: last 101\.000, 24 h open 100\.000, high 101\.000, low 100\.000, ▲ \+1\.00 %, volume 10 BTC, value 1K USDT$/);
});

test("it draws at most twice a second", () => {
  assert.equal(m.mayRender(null, 0), true);
  assert.equal(m.mayRender(1000, 1499), false);
  assert.equal(m.mayRender(1000, 1500), true);
});

test("backoffMs doubles from 1 s to a cap of 30 s, with at most 20 % jitter", () => {
  const middle = () => 0.5;
  assert.deepEqual([0, 1, 2, 3, 4, 5, 6, 20].map((n) => m.backoffMs(n, middle)), [1000, 2000, 4000, 8000, 16000, 30000, 30000, 30000]);
  assert.equal(m.backoffMs(2, () => 0), 3200);
  assert.equal(m.backoffMs(2, () => 1), 4800);
  for (let i = 0; i < 100; i += 1) {
    const wait = m.backoffMs(3);
    assert.ok(wait >= 6400 && wait <= 9600, String(wait));
  }
});
