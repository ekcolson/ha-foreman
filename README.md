# Foreman

See what your AI coding agents are doing — working, waiting on you, idle or
done — as Home Assistant sensors.

Turn a light amber when Claude Code is waiting on a permission prompt, put
agent counts on a dashboard, or get a notification when a long job finishes.
Foreman works with Claude Code through a small plugin, with
[herdr](https://herdr.dev) over SSH, and with anything else that can print a
small JSON format. It is **read-only**: it never starts, stops, prompts or
focuses an agent.

Not related to The Foreman (the server provisioning tool), and not
affiliated with herdr or any agent vendor.

## What it stores (and what it doesn't)

Each agent is reduced to two things the moment its status arrives: its tool
(`claude`, `codex`, ...) and its state. Working directories, session and pane
IDs, terminal titles, agent names, prompts and terminal output are dropped
in memory and never stored, logged, put in attributes or included in
diagnostics. The Claude Code plugin never sends them in the first place.

## Quick start: Claude Code

You need Home Assistant 2026.10 or newer, and `python3` on the machine where
Claude Code runs.

1. **Install the integration.** In Home Assistant open the Marketplace (HACS
   on releases before 2026.11), add `https://github.com/ekcolson/ha-foreman`
   as a custom repository of type Integration, install **Foreman** and
   restart Home Assistant.
2. **Add a push target.** Settings → Devices & services → Add integration →
   Foreman → **It pushes to a webhook**. Give it a name for the machine, such
   as "Desktop". A notification shows the webhook path (it's also under the
   target's **Configure** button); the full URL is
   `http://<Home Assistant LAN address>:8123/api/webhook/<id>`.
3. **Install the plugin** in Claude Code:

   ```text
   /plugin marketplace add ekcolson/ha-foreman
   /plugin install foreman@ha-foreman
   ```

   Paste the webhook URL when it asks. It's kept in your OS credential store.
4. **Check it.** Start a Claude Code session and give it something to do.
   `binary_sensor.<target>_reachable` turns on and `sensor.<target>_working`
   counts it. `<target>` is the name you gave, in lower case with spaces as
   underscores: "Desktop" becomes `desktop`.

Things to know:

- **The webhook only works on your local network.** Use Home Assistant's LAN
  address, not a reverse proxy or a remote URL: those are refused. A laptop
  away from home simply stops reporting.
- **No open sessions means unreachable.** The plugin reports each session
  every minute while it's open. With no Claude Code sessions open, nothing
  arrives, and after the target's **Unreachable after** time it shows as
  unreachable. That's by design: "nobody is working" and "can't see this
  machine" look different. The time is under the target's **Configure**
  button (default 180 s, 60–900 s).
- **Platforms:** tested on Linux (including WSL). macOS should work but is
  untested so far; native Windows is untested.
- **What gets sent:** the state, the tool name and a hash of the session id.
  Prompts, tool input and output, paths and replies never leave the machine.

For each open session a small watcher process repeats the state every minute
and reports the session ended if Claude Code exits without saying so (a
crash, a killed terminal). It exits with the session.

You can leave the URL empty in the plugin and put it in
`~/.config/foreman-push/url` instead (mode 600).

## Entities

Each target (one machine pushing, one herdr instance, or one command on one
machine) is one device with:

| Entity | Meaning |
|---|---|
| `sensor.<target>_agents` | Total agents. Attribute `by_tool`, e.g. `{"claude": 2, "codex": 1}` |
| `sensor.<target>_working` | Agents working |
| `sensor.<target>_waiting` | Agents waiting on you (herdr's "blocked") |
| `sensor.<target>_idle` | Agents idle |
| `sensor.<target>_done` | Agents done |
| `binary_sensor.<target>_needs_attention` | On while any agent is waiting |
| `binary_sensor.<target>_reachable` | Off when the target can't be read (diagnostic) |

When a target can't be read, the counts go **unavailable** rather than 0.

## Other setups

### herdr over SSH

Foreman can poll a machine over SSH and run `herdr agent list` there.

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
   → Foreman → **Poll it over SSH**). Give the target a generic name, enter host, port and
   username, then either paste the private key from `foreman`, or put the key
   file where Home Assistant can read it (e.g. `/config/.ssh/foreman`, mode
   600) and enter that path instead. A key file can be shared by several
   targets and is re-read on every poll, so replacing it rotates the key.
   Passphrase-protected keys aren't supported.

4. **Confirm the host key.** Home Assistant shows the target's SSH host key
   fingerprint and names the key file to check. Compare it with
   `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub` (or the file shown) on
   the target before submitting. The key is then pinned: if it ever changes,
   the target stops and a repair issue explains why.

The poll interval (default 30 s, 10–300 s) is under the target's
**Configure** button.

### herdr on a machine that can't be polled

A laptop that sleeps or sits behind NAT can push its herdr list instead. Add
a push target (Quick start, step 2), then install the sender from
`examples/foreman-push/`. These steps are for Linux with systemd; on macOS,
run `foreman-push` every 30 s from launchd or cron instead.

```sh
mkdir -p ~/.local/bin ~/.config/systemd/user ~/.config/foreman-push
install -m 755 examples/foreman-push/foreman-push ~/.local/bin/
install -m 644 examples/foreman-push/foreman-push.{service,timer} ~/.config/systemd/user/
( umask 077; echo "http://<Home Assistant LAN address>:8123/api/webhook/<id>" > ~/.config/foreman-push/url )
systemctl --user daemon-reload && systemctl --user enable --now foreman-push.timer
```

Every 30 s it posts `herdr agent list` to the webhook. Don't run it and the
Claude Code plugin against the same target: they overwrite each other.

Home Assistant answers 200 even for an unknown webhook id, so check that the
target's **Reachable** sensor turns on after setup. Foreman keeps only the
counts, never the posted text. A push target starts unreachable after a Home
Assistant restart, until the first push.

### herdr inside Docker containers

If herdr runs in containers on one Docker host, you can use one key on the
host instead of one per container. `examples/foreman-docker` is a forced
command that reads the container name from the target's **Command** field,
checks it against an allowlist, and runs `herdr agent list` inside that
container:

```
restrict,from="<HA IP>",command="/usr/local/bin/foreman-docker" ssh-ed25519 AAAA... foreman
```

Then add one target per container, all with the host's address, each with
its container name as the command. Give the targets generic names; the
container name is stored in Home Assistant but never shown in an entity or in diagnostics.

**Trade-off:** the wrapper's user needs Docker access, which is
root-equivalent on that host. The forced command and the allowlist are what
keep Home Assistant's key to reading agent status. Run it as a dedicated
user with no login shell, and keep the script root-owned.

### Your own sender: the generic formats

The command (SSH) or the POST body (push) doesn't have to come from herdr.
Anything that prints this JSON works, so you can feed in agents from tmux,
screen, containers or another agent CLI with a small script:

```json
{"format": "foreman/1", "agents": [{"tool": "claude", "state": "waiting"}]}
```

- `state` is one of `working`, `waiting`, `idle`, `done`; anything else
  counts as `unknown`.
- `tool` is any string; missing means `unknown`.
- Extra fields are ignored. Text before the JSON (a login banner) is skipped.

A push target also accepts one session's state per POST, so a sender can
report the moment something changes:

```json
{"format": "foreman-session/1", "session": "a1b2c3", "tool": "claude", "state": "working", "seq": 1765300000000000000}
```

- `session` is any id up to 64 characters (send a hash, not a real id).
- `state` is `working`, `waiting`, `idle`, `done`, or `ended` to remove the
  session; anything else counts as `unknown`.
- `seq` is an integer that grows with each change; an older `seq` than the
  one Foreman last saw for the session never changes its state.

Foreman keeps at most 50 sessions per target, in memory. A session it hasn't
heard from for the **Unreachable after** time is dropped, so repeat each
session's state as a heartbeat. A whole-list push clears the session table:
use one style per target.

`foreman/1` and `foreman-session/1` are stable: changes will come as new
format versions.

## Security

Treat a push target's webhook URL as a secret: anyone on your LAN who knows
it can post counts. See [docs/threat-model.md](docs/threat-model.md) for the
rest.

## Licence

Apache-2.0. See [LICENSE](LICENSE).
