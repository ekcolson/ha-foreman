# Threat model

## What we protect

- **The targets.** Machines running AI agents often hold source code, client
  work and credentials.
- **What agents are working on.** Folder names, session titles and terminal
  output can reveal clients and projects.
- **Home Assistant's SSH key** to the targets.

## What the integration collects

Per target: the number of agents in each state (working, waiting, idle,
done, unknown) and the number per tool. Nothing else is kept. Raw command
output is parsed in memory and discarded; it is never written to state,
attributes, logs, diagnostics or the recorder.

## Threats

**Someone gets Home Assistant's private key** (a backup leaks, the config
folder is read). With the recommended key line
(`restrict,from=...,command="herdr agent list"`) they can, from Home
Assistant's address only, read agent counts and tools, plus whatever else
`herdr agent list` prints (working directories, session IDs). They cannot get
a shell, run other commands, forward ports or change anything. Without the
`restrict`/`command=` options the key is a normal login key: always use them.

**Someone controls a target's output** (a compromised target or wrapper).
They can make the counts say anything. They cannot run code in Home
Assistant: the output is parsed as JSON into counts, and unexpected shapes
are rejected without being echoed into logs. Output over 1 MiB is refused
rather than buffered, stderr is discarded, and `by_tool` keeps at most 20
tool names of up to 64 characters (the rest are counted as `other`).

**Verbose logging.** At info level or below, the asyncssh library logs each
connection's host, username and command. In the Docker pattern the command
is a container name. Home Assistant's default log level (warning) hides
this; turn up `asyncssh` logging only while debugging.

**Someone intercepts the connection.** The host key is fetched at setup,
shown to the user to compare, and pinned. A different key later fails the
target and raises a repair issue; it is never silently re-trusted.

**The Docker wrapper.** Its user can run `docker`, which is root-equivalent
on that host. The forced command means Home Assistant's key can only run the
wrapper, and the wrapper only runs `herdr agent list` in containers on its
allowlist, comparing the requested name exactly and never passing input to a
shell. Keep the script root-owned and not writable by its user.

**Someone on the LAN learns a push target's webhook URL.** The webhook only
accepts requests from the local network. With the URL they can post false
counts or session states, and add sessions up to the cap of 50 per target
(more are refused). They cannot read anything back. Treat the URL as a secret.

**The Claude Code plugin.** Its hook sees every event's full input
(prompts, tool input and output, paths) on the machine. It sends only the
state, the tool name, a 16-character hash of the session id and a sequence
number; nothing else leaves the machine. It keeps one small state file per
session (state, sequence, Claude's process id) under
`~/.local/state/foreman-hook`, mode 700, and runs one watcher process per
open session that exits with it.

## Out of scope

- Hardening the targets themselves, herdr, or Home Assistant.
- Someone with admin access to Home Assistant: they can already read the key.
