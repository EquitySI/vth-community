# Writing a data source

A source downloads bars of one vendor; the core writes the dataset.

1. Set `id`, `name`, `description`, `notes` and `markets` on the `Source` class.
2. `plan(request)` cuts a `DownloadRequest` into `Chunk`s the vendor can answer in one call.
3. `fetch(chunk, request)` asks `self.http` for one chunk and returns `Bar`s. `Bar.end` is the
   end of the bar, in UTC, timezone-aware.
4. Record one answer of the vendor per chunk in `tests/fixtures/check.json`. The contract step
   replays them offline, so CI reaches no host.
5. Put every host the source reaches in `[tool.vth] hosts` and say what it sends there in
   `sends`.

A source is Python only: no compiled code, no dependency beyond the core's environment.
