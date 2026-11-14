# Working on this repo

Blueprint conventions are in [CONTRIBUTING.md](CONTRIBUTING.md). Tests:
`uv run --group test pytest`.

## Operating on the live Home Assistant server

`tools/ha.py` is a stdlib-only CLI for the REST and WebSocket APIs. Run
`python3 tools/ha.py --help` for the command list. It reads a long-lived access
token from `$HA_TOKEN_FILE`, `~/.config/home-assistant/token` or
`~/.config/tesla-export/ha_token`, and the server URL from `$HA_URL`
(default `http://homeassistant.local:8123`).

- Never print, echo, log or commit the token, and never put it on a command
  line. `ha.py` reads it from the file itself.
- **What the API can reach:** states, registries, config entries, service calls,
  UI automations/scripts/helpers, blueprints (`blueprint/save`), backups,
  system log, template rendering.
- **What it cannot reach:** Supervisor (add-ons, host, `/api/hassio/*` rejects
  long-lived tokens), and the `/config` filesystem (`configuration.yaml`,
  `packages/`). Changes there need the user to apply them through File editor,
  Studio Code Server or Samba, unless SSH access has since been set up.
- Look before you change: read the current state/config first, and tell the
  user what will change before any write (`call`, `automation-put`,
  `blueprint-install`, `backup`, any write-type `ws` command).
- Take a backup (`ha.py backup`) before risky or wide-reaching changes, such as
  integration removal, registry edits, or bulk automation edits.
- Prefer reversible changes. Record the previous value before overwriting
  something, so it can be put back.
- This repo is public. Keep house-specific details (entity IDs, device names,
  IPs, account info) out of committed files.

### Installing a blueprint from this repo

```bash
python3 tools/ha.py blueprint-install blueprints/automation/ikea/styrbar-remote.yaml --force
```

This saves to `blueprints/automation/AnalyticsEarth/<file>.yaml`, the same path
the GitHub import uses, so it updates the installed copy in place. `--force` is
needed to overwrite. Automations using the blueprint pick up changes after
`automation.reload`.
