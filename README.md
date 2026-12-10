# Foreman

See what your AI coding agents are doing — working, waiting on you, idle or
done — as Home Assistant sensors.

Foreman is a custom integration that connects over SSH to the machines where
your agents run, asks them for agent status, and turns the answer into
counts. It works with [herdr](https://herdr.dev) out of the box (it runs
`herdr agent list`), and with anything else that prints a small JSON format
(see [The generic format](#the-generic-format)). It is **read-only**: it
never starts, stops, prompts or focuses an agent.

Not affiliated with herdr or any agent vendor.

## What it stores (and what it doesn't)

Each agent is reduced to two things the moment its output arrives: its tool
(`claude`, `codex`, ...) and its state. Working directories, session and pane
IDs, terminal titles, agent names, prompts and terminal output are dropped
in memory and never stored, logged, put in attributes or included in
diagnostics.

## Entities

Each target (one herdr instance, or one command on one machine) is one
device with:

| Entity | Meaning |
|---|---|
| `sensor.<target>_agents` | Total agents. Attribute `by_tool`, e.g. `{"claude": 2, "codex": 1}` |
| `sensor.<target>_working` | Agents working |
| `sensor.<target>_waiting` | Agents waiting on you (herdr's "blocked") |
| `sensor.<target>_idle` | Agents idle |
| `sensor.<target>_done` | Agents done |
| `binary_sensor.<target>_needs_attention` | On while any agent is waiting |
| `binary_sensor.<target>_reachable` | Off when the last poll failed (diagnostic) |

When a target can't be read, the counts go **unavailable** rather than 0, so
"nobody is working" and "can't see" look different.

## Install

**HACS:** add this repository as a custom repository (category
Integration), install **Foreman**, restart Home Assistant.

**Manually:** copy `custom_components/foreman` into your Home Assistant
`config/custom_components/` folder and restart.

Requires Home Assistant 2026.10 or newer.

## Set up a target

1. **Make a dedicated key** (on any machine; keep the private half for step 3):

   ```sh
   ssh-keygen -t ed25519 -N "" -C foreman -f foreman
   ```

2. **Lock it down on the target.** Add one line to the `authorized_keys` of
   the user that runs herdr:

   ```
   restrict,from="<HA IP>",command="herdr agent list" ssh-ed25519 AAAA... foreman
   ```

   `restrict` turns off shells, terminals and forwarding. The forced command
   means the key can only print agent status, whatever Home Assistant sends.
   `from=` limits it to Home Assistant's address. Use the full path to herdr
   in `command=` if it isn't on the default `PATH`.

3. **Add the integration** (Settings → Devices & services → Add integration
   → Foreman). Give the target a generic name, enter host, port and username,
   then either paste the private key from `foreman`, or put the key file
   where Home Assistant can read it (e.g. `/config/.ssh/foreman`, mode 600)
   and enter that path instead. A key file never has to be copied around,
   can be shared by several targets, and is re-read on every poll, so
   replacing it rotates the key. Passphrase-protected keys aren't supported.

4. **Confirm the host key.** Home Assistant shows the target's SSH host key
   fingerprint (Ed25519 if the target has one) and names the key file to
   check. Compare it with `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`
   (or the file shown) on the target before submitting. The key is then pinned: if it ever
   changes, the target stops and a repair issue explains why.

The poll interval (default 30 s, 10–300 s) is under the target's
**Configure** button.

## Push targets

Some machines can't be polled: a laptop that sleeps, moves between networks
or sits behind NAT. For those, add the integration and choose **It pushes to
a webhook**. Give the target a generic name; Home Assistant creates a
local-only webhook for it and shows its path in a notification (and later
under the target's **Configure** button).

On the machine, install the sender from `examples/foreman-push/`:

```sh
mkdir -p ~/.local/bin ~/.config/systemd/user ~/.config/foreman-push
install -m 755 examples/foreman-push/foreman-push ~/.local/bin/
install -m 644 examples/foreman-push/foreman-push.{service,timer} ~/.config/systemd/user/
( umask 077; echo "http://<Home Assistant LAN address>:8123/api/webhook/<id>" > ~/.config/foreman-push/url )
systemctl --user daemon-reload && systemctl --user enable --now foreman-push.timer
```

Every 30 s it posts `herdr agent list` to the webhook. Use Home Assistant's
LAN address directly: the webhook only accepts requests from the local
network, so a reverse proxy or remote URL is refused. Treat the URL as a
secret; anyone on your LAN who knows it can post counts. Home Assistant
answers 200 even for an unknown webhook id, so check that the target's
**Reachable** sensor turns on after setup.

Foreman keeps only the counts, never the posted text. If no push arrives for
the **Unreachable after** time (default 180 s, 60–900 s) the target goes
unreachable, the same as a failed SSH poll. It also starts that way after a
Home Assistant restart, until the first push.

## The generic format

The command doesn't have to be herdr. Any command that prints this JSON
works, so you can feed in agents from tmux, screen, containers or anything
else with a small script:

```json
{"format": "foreman/1", "agents": [{"tool": "claude", "state": "waiting"}]}
```

- `state` is one of `working`, `waiting`, `idle`, `done`; anything else
  counts as `unknown`.
- `tool` is any string; missing means `unknown`.
- Extra fields are ignored. Text before the JSON (a login banner) is skipped.

`foreman/1` is a stable contract: changes will come as a new format version.

### One session at a time: `foreman-session/1`

A push target also accepts one agent session's state per POST, so a sender
can report the moment something changes instead of sending a whole list:

```json
{"format": "foreman-session/1", "session": "a1b2c3", "tool": "claude", "state": "working", "seq": 1765300000000000000}
```

- `session` is any id up to 64 characters (send a hash, not a real id).
- `state` is `working`, `waiting`, `idle`, `done`, or `ended` to remove the
  session; anything else counts as `unknown`.
- `seq` is an integer that grows with each change; an older `seq` than the
  one Foreman last saw for the session never changes its state.

Foreman keeps a table of sessions in memory (at most 50 per target). A
session it hasn't heard from for the **Unreachable after** time is dropped,
so a sender should repeat each session's state as a heartbeat (the Claude
Code plugin does this every minute). A whole-list push clears the table: use
one style per target.

## Claude Code plugin

`claude-plugin/` is a Claude Code plugin that reports every Claude Code
session on the machine to a push target as it changes: working while it
runs prompts and tools, waiting on a permission prompt, done when it
finishes a turn, idle after a minute of quiet. It sends only the state, the
tool name and a hash of the session id. Prompts, tool input and output,
paths and replies never leave the machine.

It needs `python3` and a push target (see above). Install it from this
repository's plugin marketplace:

```text
/plugin marketplace add ekcolson/ha-foreman
/plugin install foreman@ha-foreman
```

Give it the webhook URL when it asks (stored in your OS credential store),
or leave that empty and put the URL in `~/.config/foreman-push/url`. If you
used the herdr timer for this target before, turn it off
(`systemctl --user disable --now foreman-push.timer`): the two would
overwrite each other.

For each open session a small watcher process repeats the state every
minute and reports the session ended if Claude Code exits without saying so
(a crash, a killed terminal). It exits with the session. When the machine
sleeps or WSL stops, the heartbeats stop and the target goes unreachable
after the **Unreachable after** time.

## herdr inside Docker containers

If herdr runs in containers on one Docker host, you can use one key on the
host instead of one per container. `examples/foreman-docker` is a forced
command that reads the container name from the target's **Command** field,
checks it against an allowlist, and runs `herdr agent list` inside that
container:

```
restrict,from="<HA IP>",command="/usr/local/bin/foreman-docker" ssh-ed25519 AAAA... foreman
```

Then add one target per container, all with the host's address, each with
its container name as the command.

**Trade-off:** the wrapper's user needs Docker access, which is
root-equivalent on that host. The forced command and the allowlist are what
keep Home Assistant's key to reading agent status. Run it as a dedicated
user with no login shell, and keep the script root-owned.

## Security

See [docs/threat-model.md](docs/threat-model.md).

## Licence

Apache-2.0. See [LICENSE](LICENSE).
