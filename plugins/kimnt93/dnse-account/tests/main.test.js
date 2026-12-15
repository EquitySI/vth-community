"use strict";
// The account view's model and its controller, over a fake host of host API 3 with a sandbox DNSE account: it keeps the
// host's limits (one broker call per second, a snapshot every interval) and the test moves the clock. The account
// changes (a fill, a new order, a new touch) and the view has it within 5 s; a refused, missing or silent host has its
// own state.
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const main = require(path.join(__dirname, "..", "1.0.0", "main.js"));

const T0 = Date.parse("2026-12-04T07:30:00Z");

/** A sandbox DNSE account as the connector reads it, and a second, non-DNSE one. */
function fixture() {
  return {
    accounts: [
      { account_id: "acct-00000000000000a1", connector: "dnse-sandbox", environment: "SANDBOX", name: "dnse-sandbox" },
      { account_id: "acct-00000000000000b2", connector: "binance-sandbox", environment: "SANDBOX", name: "spot" },
    ],
    snapshot: {
      at: "2026-12-04T07:30:00Z",
      cash: "2480000000",
      positions: [
        { symbol: "VN30F1M", qty: "3", avg_price: "1851.30" },
        { symbol: "FPT", qty: "1000", avg_price: "127400" },
      ],
      open_orders: [{ client_order_id: "sbx-0007", symbol: "VN30F1M", side: "BUY", type: "LIMIT", qty: "2", filled: "0", price: "1850.50", status: "NEW", at: "2026-12-04T07:24:15Z" }],
      fills: [{ client_order_id: "sbx-0006", symbol: "FPT", side: "SELL", qty: "200", price: "129500", fee: "0", fee_currency: "VND", at: "2026-12-04T07:14:07Z" }],
    },
    quotes: { VN30F1M: { bid: "1852.4", ask: "1852.5", bid_size: "42", ask_size: "38", at: "2026-12-04T07:30:00Z" }, FPT: null },
  };
}

function refusal(code, message) {
  const error = new Error(message);
  error.code = code;
  return error;
}

/** The host page of host API 3 over `account`: one broker call per second, a snapshot every `interval_ms`. */
function fakeHost(account, options) {
  const calls = [];
  let lastCall = -Infinity;
  const timers = [];
  const gate = (method) => {
    calls.push(method);
    if (options && options.refuse) throw refusal("PERMISSION", "broker.read is granted to plugins of equitysi only");
    if (Date.now() - lastCall < 1000) throw refusal("RATE_LIMITED", `${method}: at most 1 call per second`);
    lastCall = Date.now();
  };
  const copy = (value) => JSON.parse(JSON.stringify(value));
  const vth = {
    hello: async () => ({ host_api: 3, theme: "light", owner: "kimnt93", name: "dnse-account", version: "1.0.0" }),
    broker: {
      accounts: async () => (gate("broker.accounts"), copy(account.accounts)),
      snapshot: async (q) => {
        gate("broker.snapshot");
        if (account.down) throw refusal("UNAVAILABLE", "the account could not be read now (TIMEOUT); the host tries again.");
        return copy({ ...account.snapshot, account_id: q.account_id });
      },
      quote: async (q) => (gate("broker.quote"), copy(account.quotes[q.symbol] ?? null)),
      subscribe: async (q, cb) => {
        gate("broker.subscribe");
        assert.ok(q.interval_ms >= 2000);
        timers.push(setInterval(() => !account.down && cb(copy(account.snapshot)), q.interval_ms));
        return `sub-${timers.length}`;
      },
      unsubscribe: async () => (gate("broker.unsubscribe"), null),
    },
    ui: {
      status: [],
      query: [],
      setStatus: async (s) => (vth.ui.status.push(s), null),
      setQuery: async (q) => (vth.ui.query.push(q), null),
    },
  };
  return { vth, calls, stop: () => timers.forEach(clearInterval) };
}

const recorder = () => ({ renders: 0, last: null, render(state) { this.renders += 1; this.last = state; } });
const flush = () => new Promise((resolve) => setImmediate(resolve));

/** Moves the mocked clock `ms` forward in steps, letting the promises of each step settle. */
async function advance(t, ms) {
  for (let done = 0; done < ms; done += 100) {
    t.mock.timers.tick(100);
    for (let n = 0; n < 5; n += 1) await flush();
  }
}

async function started(t, account, options) {
  t.mock.timers.enable({ apis: ["setTimeout", "setInterval", "Date"], now: T0 });
  const host = fakeHost(account, options);
  const view = recorder();
  const app = main.createAccount(host.vth, view, { query: options && options.query, hidden: () => Boolean(options && options.hidden && options.hidden()) });
  const run = app.start();
  await advance(t, 3500);
  await run;
  t.after(() => {
    app.stop();
    host.stop();
  });
  return { host, view, app };
}

test("decimals keep their digits and gain separators; a missing figure is unknown", () => {
  assert.equal(main.decimal("2480000000"), "2,480,000,000");
  assert.equal(main.decimal("-1851.30"), "-1,851.30");
  assert.equal(main.decimal("0.000123"), "0.000123");
  assert.equal(main.decimal(null), "unknown");
  assert.equal(main.decimal("n/a"), "n/a");
});

test("times are Vietnam time, with the date when it is not today", () => {
  assert.equal(main.timeOf("2026-12-04T07:31:07Z"), "14:31:07");
  assert.equal(main.timeOf("2026-12-03T07:31:07Z", T0), "2026-12-03 14:31:07");
  assert.equal(main.timeOf("2026-12-04T07:31:07Z", T0), "14:31:07");
});

test("the DNSE accounts are kept, the touch is read for what is held, then what is worked", () => {
  const f = fixture();
  assert.deepEqual(main.dnseAccounts(f.accounts).map((a) => a.connector), ["dnse-sandbox"]);
  assert.deepEqual(main.watchedOf(f.snapshot), ["VN30F1M", "FPT"]);
  assert.equal(main.readAccount("?account=acct-00000000000000a1"), "acct-00000000000000a1");
});

test("with a sandbox account the tab shows positions, open orders, fills and the touch", async (t) => {
  const account = fixture();
  const { host, view } = await started(t, account);
  await advance(t, 3000);
  const state = view.last;
  assert.equal(state.phase, "ready");
  assert.equal(state.chosen.connector, "dnse-sandbox");
  assert.deepEqual(state.snapshot.positions.map((p) => p.symbol), ["VN30F1M", "FPT"]);
  assert.equal(state.snapshot.open_orders.length, 1);
  assert.equal(state.snapshot.fills.length, 1);
  assert.deepEqual(state.quotes.VN30F1M, account.quotes.VN30F1M);
  assert.equal(state.quotes.FPT, null, "a touch the connector cannot prove is no quote, never zero");
  assert.ok(!host.calls.some((c) => !/^broker\.(accounts|snapshot|subscribe|quote|unsubscribe)$/.test(c)));
  assert.equal(host.vth.ui.status.at(-1).state, "running");
});

test("a change of the account is on the tab within 5 s, and the host's one call a second is kept", async (t) => {
  const account = fixture();
  const { host, view } = await started(t, account);
  account.snapshot = {
    ...account.snapshot,
    at: "2026-12-04T07:30:06Z",
    open_orders: [],
    fills: [{ client_order_id: "sbx-0007", symbol: "VN30F1M", side: "BUY", qty: "2", price: "1850.50", fee: "0", fee_currency: "VND", at: "2026-12-04T07:30:05Z" }, ...account.snapshot.fills],
    positions: [{ symbol: "VN30F1M", qty: "5", avg_price: "1850.98" }, account.snapshot.positions[1]],
  };
  account.quotes.VN30F1M = { bid: "1853.0", ask: "1853.1", bid_size: "10", ask_size: "12", at: "2026-12-04T07:30:06Z" };
  const changed = Date.now();
  let seen = null;
  for (let waited = 0; waited <= 5000 && seen === null; waited += 100) {
    await advance(t, 100);
    const s = view.last;
    if (s.snapshot.positions[0].qty === "5" && s.quotes.VN30F1M && s.quotes.VN30F1M.bid === "1853.0") seen = Date.now() - changed;
  }
  assert.ok(seen !== null && seen <= 5000, `the change showed after ${seen} ms`);
  assert.equal(view.last.snapshot.open_orders.length, 0);
  assert.equal(view.last.fresh.size, 1, "the new fill is marked");
  assert.ok(!host.calls.includes("RATE_LIMITED"));
});

test("the host refuses broker.read: the refused state, nothing read, a disconnected status", async (t) => {
  const { host, view } = await started(t, fixture(), { refuse: true });
  assert.equal(view.last.phase, "refused");
  assert.match(view.last.message, /equitysi only/);
  assert.deepEqual(host.calls, ["broker.accounts"]);
  assert.equal(host.vth.ui.status.at(-1).state, "disconnected");
});

test("a host without host API 3 has no vth.broker: the no-API state and no broker call", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "setInterval", "Date"], now: T0 });
  const host = fakeHost(fixture());
  delete host.vth.broker;
  host.vth.hello = async () => ({ host_api: 1, theme: "light" });
  const view = recorder();
  await main.createAccount(host.vth, view, {}).start();
  assert.equal(view.last.phase, "noapi");
  assert.equal(host.vth.ui.status.at(-1).state, "disconnected");
});

test("no DNSE account connected: the empty state", async (t) => {
  const account = fixture();
  account.accounts = [account.accounts[1]];
  const { view } = await started(t, account);
  assert.equal(view.last.phase, "empty");
});

test("a silent connector turns the tab grey with its message, and it comes back by itself", async (t) => {
  const account = fixture();
  const { view } = await started(t, account);
  account.down = true;
  await advance(t, 12000);
  assert.equal(view.last.health.state, "unavailable");
  assert.match(view.last.health.message, /could not be read now/);
  assert.ok(view.last.snapshot, "the last snapshot stays");
  account.down = false;
  await advance(t, 4000);
  assert.equal(view.last.health.state, "ok");
});

test("a hidden tab is paused and asks nothing", async (t) => {
  let hidden = false;
  const account = fixture();
  const { host, view } = await started(t, account, { hidden: () => hidden });
  hidden = true;
  await advance(t, 1500);
  const calls = host.calls.length;
  await advance(t, 5000);
  assert.equal(view.last.health.state, "paused");
  assert.equal(host.calls.length, calls);
});

test("the address's account is read first; picking another writes the address", async (t) => {
  const account = fixture();
  account.accounts.push({ account_id: "acct-00000000000000c3", connector: "dnse", environment: "LIVE", name: "dnse-main" });
  const { host, view, app } = await started(t, account, { query: "?account=acct-00000000000000c3" });
  assert.equal(view.last.chosen.environment, "LIVE");
  let done = false;
  app.pick("acct-00000000000000a1").then(() => (done = true));
  for (let waited = 0; waited < 10000 && !done; waited += 500) await advance(t, 500);
  assert.ok(done);
  assert.equal(view.last.chosen.account_id, "acct-00000000000000a1");
  assert.deepEqual(host.vth.ui.query.at(-1), {});
});
