"use strict";
// Demo worker: shows the CPU and memory of this server and the token use of your agent sessions.
// A worker plugin is this one classic script, run in a Web Worker with no page: it has no DOM, no
// storage and no network (its `connect` is empty), so it draws by sending the host a view, a tree of
// data (vth.view.render), and the host draws it with its own components. A click on a control comes
// back as an event (vth.view.onEvent) and the plugin answers it with a new view. The top half is pure
// and tested with `node --test`; the bottom half runs only inside the host.

const GROUPS = [
  { value: "day", label: "Day" },
  { value: "model", label: "Model" },
  { value: "harness", label: "Harness" },
];
const USAGE_ROWS = 20;

/** A data node: `props` plus `status: "loading"` while its data has not come yet. */
function loading(props, ready) {
  return ready ? props : { ...props, status: "loading" };
}

/** The view of `state` ({sample, usage, group, error}) as a vth.view.v1 tree: data only, no HTML. */
function viewOf(state) {
  const sample = state.sample;
  const rows = state.usage ? state.usage.rows.slice(0, USAGE_ROWS) : [];
  const children = [{ t: "Heading", props: { text: "Demo worker", level: 2 } }];
  if (state.error) {
    children.push({ t: "Alert", props: { tone: "error", text: state.error } });
  }
  children.push(
    {
      t: "Row",
      props: { gap: 3, wrap: true },
      children: [
        {
          t: "Metric",
          props: loading({ label: "CPU", value: sample ? sample.cpu.percent : null, format: { as: "percent", decimals: 1 } }, sample),
        },
        {
          t: "Metric",
          props: loading({ label: "Memory", value: sample ? sample.memory.percent : null, format: { as: "percent", decimals: 1 } }, sample),
        },
      ],
    },
    {
      t: "Select",
      key: "group",
      props: { label: "Usage by", options: GROUPS, value: state.group },
    },
    {
      t: "Table",
      props: loading(
        {
          columns: [
            { key: "key", title: "Key" },
            { key: "turns", title: "Turns", align: "end", format: { as: "number" } },
            { key: "tokens", title: "Tokens", align: "end", format: { as: "number" } },
            { key: "cost", title: "Cost", align: "end", format: { as: "money", currency: "USD", decimals: 2 } },
          ],
          rows: rows.map((row) => ({
            key: row.key,
            turns: row.turns,
            tokens: row.input_tokens + row.output_tokens,
            cost: row.cost_known ? row.cost_usd : null,
          })),
        },
        state.usage,
      ),
    },
    { t: "Button", key: "refresh", props: { label: "Refresh" } },
  );
  return { t: "Stack", props: { gap: 4 }, children };
}

/** The state after the person used the control `key` with `value`; null for an event it ignores. */
function afterEvent(state, key, value) {
  if (key === "group" && GROUPS.some((group) => group.value === value)) return { ...state, group: value, usage: null };
  if (key === "refresh" && value === true) return { ...state, sample: null, usage: null, error: null };
  return null;
}

function start() {
  let state = { sample: null, usage: null, group: GROUPS[0].value, error: null };
  const draw = () => vth.view.render(viewOf(state)).catch(() => {});

  const load = async () => {
    try {
      const [sample, usage] = await Promise.all([
        vth.system.sample({ metrics: ["cpu", "memory"] }),
        vth.usage.summary({ group_by: state.group }),
      ]);
      state = { ...state, sample, usage, error: null };
      draw();
      vth.ui.setStatus({ state: "running" }).catch(() => {});
    } catch (error) {
      state = { ...state, error: `The host refused a read: ${error.message}` };
      draw();
      vth.ui.setStatus({ state: "disconnected", detail: state.error.slice(0, 200) }).catch(() => {});
    }
  };

  vth.view.onEvent((event) => {
    const next = afterEvent(state, event.key, event.value);
    if (next === null) return;
    state = next;
    draw();
    load();
  });
  draw();
  load();
}

if (typeof module !== "undefined") module.exports = { GROUPS, afterEvent, viewOf };
if (typeof vth !== "undefined") start();
