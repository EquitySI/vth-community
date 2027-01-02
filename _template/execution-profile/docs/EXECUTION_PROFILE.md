# Writing an execution profile

`src/execution-profile.yaml` is the whole plugin, schema `vt.exec.profile.v1`. Its comments say for
each field what it means, whether it is hard or an aim, and what `none` does. The full rules are in
vth: [Spec 44](https://github.com/EquitySI/vth/blob/main/specs/44_EXECUTION_PROFILES.md), and
[An execution profile as a plugin](https://github.com/EquitySI/vth/blob/main/docs/extending/execution-profile.md).

An execution profile is not a market profile. A market profile describes the fees, lots and hours of
a market; an execution profile says how one order is worked, and names no market profile.

## The fields

| Field | Values | Kind | `none` |
|---|---|---|---|
| `schema`, `id`, `version` | `vt.exec.profile.v1`, the name of the folder, `"1.0.0"` | | |
| `title`, `summary` | one line of at most 60, and of at most 200 characters | | |
| `algorithm` | `name`, `version` (the major, as text) and `options` | hard | refused |
| `timing.hours` | `always`, or `timezone`, `days` and `sessions` | hard | refused |
| `timing.window` | trading time, at most `24h` | aim | refused |
| `timing.pace` | `5s` to `6h` | aim | refused |
| `timing.latest_end` | `after` and `before_close` | hard | that one does not end the run |
| `timing.pauses` | times inside the sessions | hard | no pause |
| `timing.at_end` | `last-order`, `cancel` or `leave` | hard | refused |
| `timing.last_order_before` | a time | aim | there is no last order |
| `price.first` | `passive` or `cross` | aim | refused |
| `price.rest_for` | a time, at most the pace | aim | only with `cross` |
| `price.cross_when_behind` | 1 to 1,000 slices | aim | does not cross to catch up |
| `size.largest_slice` | `share_of_order` (above 0, at most 1) and `value` | hard | `value`: no limit in value |
| `size.volume_share` | `share` and `over` (`1m` or more) | hard | the volume does not limit a slice |
| `data.max_quote_age` | above 0, at most `5s` | hard | refused |

A run never breaks a hard rule. It follows an aim when the market allows it. The kind comes from vth
and no file changes it.

## A file must hold together

vth refuses the whole file, and names the field, when:

- a field is missing, unknown, written twice or out of its range;
- the pace is longer than the window, or a passive order rests longer than the pace;
- the window and the time for the last order are longer than `latest_end.after`;
- all slices together cannot reach the order: 10 slices of at most 0.05 of the order fill half of it;
- a session crosses midnight, two sessions overlap, or a pause is not inside one session;
- `hours: always` comes without `latest_end.after`, or with `before_close` or a pause;
- `at_end: last-order` has no `last_order_before`, or another end has one;
- `first: passive` has no `rest_for`, or `first: cross` has one.

## Check it and try it

```sh
vth exec profiles check src/execution-profile.yaml
make check
make build
```

`check` shows every rule in one sentence, with its kind. It stores nothing. vth reads a file by its
name only for a person on their own terminal; a program, such as an agent, passes it on standard
input, `vth exec profiles check - < src/execution-profile.yaml`.

To see the entry as an installed plugin, type these on your own terminal, at the repository root (a
program cannot install or remove a plugin):

```sh
vth plugins install <you>/<name> --path execution-profile/<you>/<name> --dry-run
vth plugins install <you>/<name> --path execution-profile/<you>/<name>
vth exec profiles show <you>/<name>
vth plugins remove <you>/<name>
```

A stored version never changes: for other content raise `version`.
