# Claude Code plugins

[![License: MIT](https://img.shields.io/github/license/bAngerman/claude-skills)](LICENSE)
[![Claude Code plugin marketplace](https://img.shields.io/badge/Claude%20Code-plugin%20marketplace-D97757)](https://code.claude.com/docs/en/plugin-marketplaces)

A small [Claude Code plugin marketplace](https://code.claude.com/docs/en/plugin-marketplaces) for Laravel work.

```
/plugin marketplace add bAngerman/claude-skills
/plugin install load-testing@bangerman
```

| Plugin | What it does |
|---|---|
| [load-testing](plugins/load-testing) | k6 probes that give a paced, low-volume p50/p95 per page (with network and PHP "floors" in every round), compared run to run, plus ramped load tests. Logs in to Filament panels, Breeze/Fortify forms, or a custom login. |

Each command runs only when you invoke it. See the plugin's README for prerequisites (k6, python3) and the environment file format.
