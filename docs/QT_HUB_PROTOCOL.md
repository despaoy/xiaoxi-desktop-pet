# Qt hub host protocol

The main Qt process owns SQLite, plugins, timers and OS commands. Its event loop
also serves the transparent WebP widget, tray, menu and notifications. The hub
starts in a separate Qt process on demand. It receives JSON-compatible snapshots
and sends allowlisted intents. The child does not
open the database, load plugins, or write application data. The Qt theme preference uses QSettings.

## Messages

Child request: `{id: unique string, action: string, payload: object}`.
Host result: `{event: "result", id, ok, result?, error?, snapshot?}`.
Child state: `{event: "minimized", value: boolean}` suspends snapshot reads while
the window is minimized. Restoring a visible window requests fresh data immediately.
The host still runs timers and reminders. Editing-state acknowledgements do not
force a snapshot. When the window is visible, a command result may carry the
new snapshot in the same message. Success without a snapshot leaves the current
controls intact until the next refresh. Only active views and open editors need
the latest snapshot immediately. The request cache holds acknowledgements only.
Host snapshot: `{event: "snapshot", snapshot: object}`.
Host lifecycle: `{event: "show", page?, editor?}`, `{event: "hide"}`, `{event: "shutdown"}`.
Child lifecycle: `{event: "ready"}`, `{event: "error", error: string}`.

`HubWindow(send_command)` exposes `apply_snapshot`, `apply_result`, and
`select_page`. Close hides the window and sends `window.close`, not app exit.
Request IDs are deduplicated in the host (last 256). Requests are bounded to
65,536 JSON characters. The main Qt thread dispatches commands and collects worker results. A bounded background
writer prevents a blocked child from blocking the desktop UI. The hub has 12 seconds to start.
Startup failures and IPC errors trigger an error dialog and a log entry.
The next open request starts a fresh Qt process. Explicit exit stops the child before closing SQLite.

## Desktop interaction preferences

The settings snapshot includes a desktop object with snap, smooth, fullscreen and
passthrough booleans (enabled by default). The settings.desktop request takes
one key and an enabled boolean. Fullscreen suppression is temporary and never
overwrites the explicit visibility choice. A tray recall overrides the active
fullscreen session. The native character window snaps using the combined visible bounds of the built-in animations in logical work-area coordinates.

## Allowlist and payloads

- `action.invoke`: `{id}` from the live shared registry, including plugin actions.
- `timer.start` and `timer.break`: optional integer `minutes` (1–240 focus, 1–60 break). Each mode remembers its duration.
- `timer.configure`: any subset of `focus`, `break`, `focus_presets`, `break_presets`. Each preset array contains four distinct valid durations.
- `timer.adjust`: `{delta:5|-5}` changes only this round, preserving elapsed time. The total cannot exceed 240 minutes and remaining time must stay positive.
- `timer.pause`, `timer.resume`, `timer.stop`: no domain fields. Timer requests include the last observed `timer_revision` to reject stale changes.
- `presence.set`: `{key,value}`. `codex.enabled`, `codex.alerts`, `research.gpu`: `{enabled:bool}`.
- `research.watch`, `custom.import`: `{path}`. `research.remote`: `{alias,path}`. `research.stop`: `{id}` (defaults to `log`). `custom.play`, `custom.delete`: `{id}`.
- `rules.pool`: `{clip,enabled}`. `rules.bind`: `{event,clip}`. `rules.condition`: `{event,condition}`. `rules.check` and `rules.preview`: `{event}`. `rules.delay`: `{seconds:15|30|60|120}`.
- `report.select`: `{period}` with string values '0' through '6' or 'week'.
- `todo.save`: `{id?, title}`; `todo.toggle`: `{id, done: bool}`;
  `todo.delete`: `{id}`. Omit ID to create. Completion timestamps are retained.
- `reminder.save`: `{id?, title, minutes, interval}` or `{id?,title,due,interval}`.
  Due is a future local ISO datetime without timezone. Interval is minutes, zero
  for one-shot. `reminder.delete`, `reminder.snooze`: `{id}`. Snooze creates a
  separate five-minute reminder and leaves the recurrence unchanged.
- `shortcut.save`: `{id?,name,target,kind}`; kind is `入口` or `场景`. A scene
  target is comma-separated names of existing entries, not executable code.
  `shortcut.delete`, `shortcut.launch`: `{id}`.
- `usage.range`: `{days:1|7|30}`; `usage.scope`: `{scope:all|screen}`; `usage.enabled`: `{enabled:bool}`;
  `usage.category`: `{id,category}` (built-in category code or label only);
  `usage.limit`: `{id,minutes}`; `usage.break`: `{minutes}` (0–1440, zero off).
- `settings.focused`, `settings.dnd`, `settings.speech`,
  `settings.favorite_hotkeys`, `settings.startup`: `{enabled:bool}`.
- `settings.behavior`: `{key,enabled:bool}`; key is actions or responses.
- `settings.frequency`: `{value}` (low, normal or high).
- `settings.drag_mode`: {mode}, one of free, shift or locked. The host applies the saved mode on renderer readiness.
- `settings.recall` shows the character on the pointer’s screen.
- `settings.visible`: `{visible:bool}`; `settings.scale`: `{scale}` (0.5–1.25,
  requires an active renderer); `settings.favorites`: `{ids}` (up to four unique registered IDs);
  `settings.double_click`: `{id}` (registered companion action).
- `plugin.enabled`: `{id,enabled:bool}`; applies on restart, does not hot unload.
- `language.save`: `{kind,key,lines}`; kind is events/actions and key must exist.
  `language.preview`: `{kind,key}`. Writes only the user-data override atomically.
- `command.run`: `{text}` invokes the existing local command parser, not a shell.

- `data.open`, `plugins.open`, `app.exit`, `window.close`: `{}`.
- `window.editing`: `{editing:bool}` transient focus state only, no keystrokes.

UI retains confirmations before delete/lock/startup actions and communicates
pending/error states. Tests must mock OS actions, never lock or alter the test OS.

## Snapshot

Top-level: version, now, timer, timer_revision, timer_options, focused, dnd, todos, reminders,
shortcuts, actions, favorites, usage, settings, plugins, history, summary,
language, presence, custom, rules, codex, research, report, workbench_errors. Existing timer/reminder/todo record formats are preserved.

Actions have id/title/category/enabled. Usage has days/enabled/total/daily,
records `{id,display,category,seconds,limit}`, categories `{name,seconds}`,
category_choices `{id,label}`, break_minutes, error. Errors have total null,
not fake zero. Settings include behavior/speech/pet_visible/scale/double_click,
favorite_hotkeys/startup/renderer_mode/hotkey_registered. Plugin records preserve
runtime status separately from configured enabled state. Summary counts planned
focus minutes and today's completed todos. Language maps event/action keys to
line arrays. History retains the existing notification records.

Visible snapshots refresh at most once a second except after an explicit
command/show. Qt process PID is excluded from usage tracking. Editing focus
suppresses ambient interactions.
