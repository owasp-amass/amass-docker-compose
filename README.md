<p align="center">
  <img src="https://raw.githubusercontent.com/owasp-amass/docs/master/images/amass_banner.png" alt="OWASP Amass: attack surface mapping and asset discovery" width="720">
</p>

# Amass with Docker Compose

[![License](https://img.shields.io/badge/license-Apache%202.0-blue)](LICENSE)
[![Discord](https://img.shields.io/discord/433729817918308352.svg?logo=discord&label=Discord)](https://discord.gg/ANTyEDUXt5)

**The whole [OWASP Amass](https://github.com/owasp-amass/amass) framework, started
with one command.** You get the collection engine, a PostgreSQL Asset Database
and every Amass command. If you want them, you also get the AI features: questions
in plain language, a graph explorer, and tools for the AI assistant you already
use.

## Quick start

You need [Docker](https://www.docker.com/products/docker-desktop/) with Compose,
Git, and Python 3.

```bash
git clone https://github.com/owasp-amass/amass-docker-compose.git
cd amass-docker-compose
./scripts/up                                          # start
docker compose run --rm enum -d example.com           # collect
docker compose run --rm lens report -d example.com    # read the results
./scripts/down                                        # stop, keeping your data
```

On Windows, use `scripts\up.cmd` and `scripts\down.cmd`.

The first start builds the images, so it takes a while. It also makes the
database's passwords and saves them in `.env`, and asks whether to turn on the AI
features. Collection is passive unless you add `-active`, which contacts the
target's hosts: use it only on assets you own or may test.

### The `amass` command

To type `amass lens report -d example.com` from any directory, install the small
wrapper once and open a new terminal. It adds Tab completion too:

```bash
./bin/amass completion install        # Windows: bin\amass.cmd completion install
```

## Everyday use

| To | Run |
| --- | --- |
| Collect | `docker compose run --rm enum -d example.com` |
| See one view of the results | `docker compose run --rm lens exposure -d example.com` |
| Decide what Amass proposes | `docker compose run --rm review proposals` |
| Open the graph explorer (needs `--llm`) | `docker compose run --rm viz -d example.com` |
| Write findings for another tool | `docker compose run --rm export findings -d example.com -format csv` |
| Add a data source key | `docker compose run --rm -T secrets set Shodan apikey < shodan.key` |
| See which sources take keys | `docker compose run --rm enum -list-sources` |

Each service takes the flags of the Amass command it runs; add `-h` to see them.

## Options of `./scripts/up`

| Option | What it does |
| --- | --- |
| `--llm`, `--no-llm` | Turns the AI features on or off: the model, the MCP server and the graph explorer |
| `--chat` | Adds a chat page in your browser (with `--llm`) |
| `--crowler`, `--no-crowler` | Adds or removes the CROWler, a heavier web crawler that reads pages in real browsers |
| `--branch NAME` | Builds another branch or tag of Amass and the Asset Database |
| `--local [PATH]` | Builds Amass from your own checkout |

`--llm` and `--crowler` are remembered for the next start.

With the AI features on, connect the assistant you use (Claude, Cursor, VS Code,
Gemini CLI and others):

```bash
bash scripts/ai-connect.sh --operator
```

## Settings and data

| Path | What it holds |
| --- | --- |
| `.env` | Passwords, ports and the model to use ([`.env.example`](.env.example) lists them) |
| `config/config.yaml` | The Amass configuration |
| `versions.env` | The versions of Amass and the Asset Database that are built |
| `assetdb/` | The database |
| `data/` | Keys, tokens, trained models and working files |
| `output/` | Files the exports write |

Your data stays on your computer: in this directory, and in Docker volumes for
the CROWler's own. Nothing accepts connections from other computers: the
database is on `127.0.0.1:55433` and the MCP server on `127.0.0.1:18090`.

PostgreSQL keeps the passwords it was created with, so to choose your own, set
`POSTGRES_PASSWORD` and `AMASS_PASSWORD` in `.env` before the first start.

## Update

```bash
./scripts/down
git pull
./scripts/up
```

`up` builds the versions named in `versions.env` and brings the database up to
date. **Back up `.env`, `config/`, `assetdb/` and `data/` first**, with the stack
stopped. `data/state/.secrets-key` opens the keys stored in the database: back up
both, and store the two copies apart, since together they open every stored key.

## Documentation

- [Amass with Docker Compose](https://owasp-amass.github.io/docs/docker/): every
  service and setting
- [Models](https://owasp-amass.github.io/docs/docker/models/): local and hosted
  models, and their keys
- [AI assistants](https://owasp-amass.github.io/docs/docker/assistants/):
  connecting one, and what it may do
- [The CROWler](https://owasp-amass.github.io/docs/docker/crowler/)
- [Troubleshooting](https://owasp-amass.github.io/docs/docker/troubleshooting/)
- [Using Amass](https://owasp-amass.github.io/docs/usage/)

## Getting help and contributing

Ask questions on [Discord](https://discord.gg/ANTyEDUXt5), where the community can
help. Please keep GitHub
[issues](https://github.com/owasp-amass/amass-docker-compose/issues) for bugs and
feature requests.

## Corporate supporters

[![WhoisXML API](https://raw.githubusercontent.com/owasp-amass/docs/master/images/supporters/whoisxmlapi_logo.png)](https://www.whoisxmlapi.com/)

## License

[Apache License 2.0](LICENSE). OWASP Amass and any contributions are Copyright ©
Jeff Foley 2017-2026. Some subcomponents have separate licenses.
