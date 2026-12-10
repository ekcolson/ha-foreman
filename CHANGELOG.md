# Changelog

## 0.4.1 (first public release)

- A manual refresh of a quiet push target no longer makes its old counts look fresh.
- The setup screens refuse a blank target name.
- The example push sender keeps the webhook URL out of curl's command line, where other users on the machine could see it.
- Brand icon, shown in Home Assistant 2026.3 and later.
- README rewritten around the Claude Code quick start.

Claude Code plugin: 0.1.0, unchanged.

## 0.4.0

- Push targets accept one session's state at a time (`foreman-session/1`).
- Claude Code plugin 0.1.0: reports each session's state as it changes.

## 0.3.0

- Push targets: a machine posts its status to a local-only webhook, for laptops and machines Home Assistant can't reach.

## 0.2.0

- An SSH target can use a key file instead of a pasted key; it is re-read on every poll.

## 0.1.0

- First version: SSH targets running herdr or any command that prints `foreman/1`.
