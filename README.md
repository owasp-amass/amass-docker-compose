# [![OWASP Logo](https://github.com/owasp-amass/amass/blob/master/images/owasp_logo.png) OWASP Amass](https://owasp.org/www-project-amass/)

<p align="center">
  <img src="https://github.com/owasp-amass/amass/blob/master/images/amass_video.gif">
</p>

[![OWASP Flagship](https://img.shields.io/badge/owasp-flagship%20project-48A646.svg)](https://owasp.org/projects/#sec-flagships)
[![License](https://img.shields.io/badge/license-apache%202-blue)](https://www.apache.org/licenses/LICENSE-2.0)
[![Follow on Twitter](https://img.shields.io/twitter/follow/owaspamass.svg?logo=twitter)](https://twitter.com/owaspamass)
[![Chat on Discord](https://img.shields.io/discord/433729817918308352.svg?logo=discord)](https://discord.gg/t7j6FeShKb)

**This repo is currently in a beta state. Use at your own risk**

The OWASP Amass Project performs network mapping of attack surfaces and external asset discovery using open source information gathering and active reconnaissance techniques.

## AI feature-branch environment (development)

The `feature/ai-investigation-inference` branch uses **one integrated
`compose.yaml`** with all existing Amass subcommands, the `amass ai`
subcommand, classifier, MCP server, and optional inference provider.
The release deployment on the default branch is unchanged.

After configuring the test checkout and credentials, start the stack with the
turnkey wrapper (`./scripts/up` on macOS/Linux; `scripts\up.cmd` or `.\scripts\up.ps1` on Windows) and
stop it with `./scripts/down`:

```bash
./scripts/up                 # first run asks whether to enable LLM features; or ./scripts/up --llm
python3 scripts/ai-doctor.py

# AI is a regular Compose service whose entrypoint is /bin/amass ai
docker compose run --rm ai -question "Which organizations are associated with owasp.org?" -format text ask

# Legacy subcommands are unchanged
docker compose run --rm enum -h
```

Collection and the always-on classifier run with no LLM by default; `--llm`
adds model inference, the MCP server and (with `--chat`) a chat UI. `--local`
builds from a sibling checkout and `--branch NAME` from another branch; the
Windows wrappers and every flag are documented in [AI.md](AI.md).

**This branch uses its own resources by default:** Docker project
`amass`, PostgreSQL on localhost port `55433`, MCP on localhost
port `18090`, and separate data directories. Do not reuse production
database volumes or assume the default-branch published images are in use.

To use Amass from the AI assistant you already have (Claude, Cursor, VS
Code, Codex, Gemini CLI and others), run `bash scripts/ai-connect.sh
--operator` after the stack is up: the assistant can then start
enumerations (each one approved by you), answer questions, draw graphs,
review proposals and help add data source keys. Without an assistant,
`./scripts/up --llm --chat` adds a local chat UI.

See [AI.md](AI.md) for provider settings, classifier training, connecting
assistants over MCP and test-stack checks.

### The CROWler, a heavier web crawler

Amass's built-in crawler reads a page's HTML as the server sends it.
[The CROWler](https://github.com/pzaino/thecrowler) reads each page in a real
browser, so it also finds what a site builds with JavaScript. It is opt-in:

```bash
./scripts/up --crowler       # with any other flags; --no-crowler stops it
```

The first run takes several minutes. It:

* fetches the CROWler's source, and its maintainer's configuration for Amass, at pinned commits into `data/crowler`, and changes a few of that configuration's settings (listed in `scripts/_crowler.py`): what the CROWler keeps of a page, and how deep and how many pages a site it reads. It also corrects one field name in the source before building it (`SOURCE_PATCHES` in the same script), without which the CROWler keeps no page's HTTP status;
* copies this repository's detection rules and the plugin they call (`crowler/rules` and `crowler/plugins`) into that source, and makes the configuration load plugins from their files. The rules ask each page the CROWler reads which version of a client-side library it is running (see below);
* builds the CROWler's engine and API from that source, and starts them with a PostgreSQL database and four browsers of their own, so that four sites are crawled at once: seven more containers. `CROWLER_BROWSERS` in `.env` sets another number of browsers, from 1 to 8; each uses a processor core and up to about 2 GB of memory while it crawls;
* generates the CROWler's passwords in `.env`, gives the CROWler an account for Amass, and stores that account encrypted in the Asset Database, where the engine finds it.

It also tells Amass to use the CROWler, by adding this to `config/config.yaml`
unless a `crowler` section is already there (remove the lines to stop using
it):

```yaml
options:
  crowler:
    url: "http://crowler-api:8080"
    allow_http: true
    wait: 25m     # how long one site may take it
    images: /crowler-images   # where Amass sees its screenshots
```

Active enumerations started after that hand the CROWler the sites of the live
web hosts in scope, and the built-in crawler takes a site back whenever the
CROWler cannot crawl it. Nothing of the CROWler listens on your computer:
only the Amass engine reaches its API. The CROWler's browser sends its
requests to the sites in scope from this computer, as the engine does.

#### Screenshots

The CROWler takes a screenshot of each site's start page, the whole page as
its browser drew it, and of no other page. Its engine writes the image to the
Docker volume `amass_crowler-images`, which the Amass engine and the server
that draws the Explorer mount read-only at `/crowler-images`. When a site's
crawl ends, Amass marks the start page's URL with a `screenshot` property
naming the image, and the Explorer shows the image with that URL's details:
the top of it, and a link that opens the whole image.

The `images` line above is what turns this on in Amass: a `crowler` section
of your own without it stores no screenshot.

The CROWler never deletes an image, and each run takes a new one of every
site. So each `./scripts/up --crowler` removes the screenshots older than 30
days from the volume. `CROWLER_IMAGE_DAYS` in `.env` sets another number of
days, and `0` keeps every image. A page marked with an image that is gone is
shown without one. To empty the volume at once, stop the stack and remove
it:

```bash
./scripts/down
docker volume rm amass_crowler-images
```

#### Library versions

The CROWler runs its detection rules on every page it reads. The rules in
`crowler/rules/amass-libraries-ruleset.json` each name a library and a
property of the running page where that library reports its own version
(for jQuery, `jQuery.fn.jquery`). The plugin
`crowler/plugins/amass_library_version.js` reads that one property in the
browser and returns the version when there is one. It calls no function and
changes nothing in the page. Amass stores each answer on the page's URL as a
`library` property, such as `jquery 3.6.0`, and its services and vulnerable
software lenses then treat the library as software of the host.

| Library | Read from |
| --- | --- |
| jQuery | `jQuery.fn.jquery` |
| Bootstrap | `jQuery.fn.tooltip.Constructor.VERSION`, or `bootstrap.Tooltip.VERSION` |
| AngularJS | `angular.version.full` |
| CKEditor 4 | `CKEDITOR.version` |

To add a library, add a rule whose `object_name` is a lower-case key and
whose plugin argument is the property, then add a `library` fingerprint with
that key to `internal/semantics/product_fingerprints.json` in Amass, which
names the product and cites the library's own documentation of the property.
A library the Amass catalog does not know is stored and not reported.

`./scripts/down` stops it with the rest of the stack. Its database is the
Docker volume `amass_crowler-db`, which holds nothing Amass has not already
stored. In `.env`, `CROWLER_SRC_SHA` and `CROWLER_CONFIG_SHA` name other
commits to build from, and `CROWLER_VDI_IMAGE` another browser image.

## Docker Compose Setup Instructions

> The following instructions and port `55432` refer to the ordinary
> release deployment. For the AI feature branch, use [AI.md](AI.md).

### Install the Compose Directory

1. Be sure you have an up-to-date version of Docker or Docker Desktop on your system.
2. Clone this repo: `git clone https://github.com/owasp-amass/amass-docker-compose.git`
3. Optional: you may want to rename the directory to something smaller (e.g. `amass`)
4. Make the local repo your current working directory: `cd amass-docker-compose`

### Configure the Compose Environment

1. Recommended: open the `.env` file and assign a new POSTGRES_PASSWORD and AMASS_PASSWORD. Save. **This cannot be performed after you start the Docker Compose and the database has been created.**
2. Make desired changes to the `config.yaml` file, being sure to replace the password field of the `database` value with the password you assigned as your AMASS_PASSWORD. Save.
3. Optional: add data source keys. They are kept encrypted in the Asset Database, where every engine on it finds them: `docker compose run --rm -T secrets set Shodan apikey < shodan.key`, and `docker compose run --rm secrets list` to see what is stored. Their key, `data/state/.secrets-key`, is made by `./scripts/up`; back it up with the database. `docker compose run --rm enum -list-sources` shows which data sources need keys, and which fields each reads.

### Build the Docker Images

1. Your Amass framework is now configured and ready to be built. Docker Compose will build the required images and start them correctly when you perform your first `amass` command execution.
2. Type the following to get started: `docker compose run --rm enum -d owasp.org`
3. If the build process times out, simply execute the command again to resume.

### Details about the Docker Environment

* All persistent data exists on your host in the local repo root directory.
* The `assetdb` is a [PostgreSQL](https://github.com/postgres/postgres) database reachable from your localhost on port 55432.
* Config files in the local repo are automatically mapped to where components expect to find them in the Docker environment.
* Interact with the framework using the client program: `docker compose run --rm subs -names -d owasp.org`
* Open the graph explorer at a domain, an organization or any stored asset: `docker compose run --rm viz -d owasp.org` prints a link to open in your browser.

### The `amass` Command and Tab Completion

The `bin` directory holds an `amass` command that runs the Amass command line
in these Compose services, from any directory: `amass lens attack -d
owasp.org` runs `docker compose run --rm lens attack -d owasp.org` here.
It works on Linux, macOS and Windows (it needs Python, as `scripts/up` does).

Set it up once, from this directory:

* Linux and macOS: `./bin/amass completion install`
* Windows: `bin\amass.cmd completion install`

That puts `bin` on your PATH and sets up Tab completion in your shell (bash,
zsh, fish or PowerShell; name one to choose: `completion install zsh`). Open a
new terminal, then press Tab after `amass` to complete subcommands, commands
and flags, each shown with its help. Completion asks a running container
(the `mcp` or `engine` service) when there is one, which is quick, or starts a
short-lived one. On Windows, PowerShell loads the completion from your profile
only when its execution policy allows scripts:
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

### Update Process for the Compose Environment

1. Make the local repo your current working directory: `cd amass-docker-compose`
2. Shutdown the Amass framework within the Docker environment: `docker compose down`
3. Backup the `.env` and `config/config.yaml` files, and `data/state/.secrets-key`.
4. Backup the following directories: `assetdb`, `data`, and `logs`
5. Update the compose local repo with the following command: `git pull origin master`
6. Restore the files and directories backed up in Steps 3 and 4.

### Update Process for the Images

1. Make the local repo your current working directory: `cd amass-docker-compose`
2. Shutdown the Amass framework within the Docker environment: `docker compose down`
3. Update components from their GitHub repos: `docker compose build --pull --no-cache`
4. Your Amass framework is now up-to-date with the latest changes to the project.

## Corporate Supporters

[![WhoisXML API Logo](https://github.com/owasp-amass/amass/blob/master/images/whoisxmlapi_logo.png)](https://www.whoisxmlapi.com/)

## Testimonials

### [![Accenture Logo](https://github.com/owasp-amass/amass/blob/master/images/accenture_logo.png) Accenture](https://www.accenture.com/)

*"Accenture’s adversary simulation team has used Amass as our primary tool suite on a variety of external enumeration projects and attack surface assessments for clients. It’s been an absolutely invaluable basis for infrastructure enumeration, and we’re really grateful for all the hard work that’s gone into making and maintaining it – it’s made our job much easier!"*

\- Max Deighton, Accenture Cyber Defense Manager

### [![Visma Logo](https://github.com/owasp-amass/amass/blob/master/images/visma_logo.png) Visma](https://www.visma.com/)

*"For an internal red team, the organisational structure of Visma puts us against a unique challenge. Having sufficient, continuous visibility over our external attack surface is an integral part of being able to efficiently carry out our task. When dealing with hundreds of companies with different products and supporting infrastructure we need to always be on top of our game.*

*For years, OWASP Amass has been a staple in the asset reconnaissance field, and keeps proving its worth time after time. The tool keeps constantly evolving and improving to adapt to the new trends in this area."*

\- Joona Hoikkala ([@joohoi](https://github.com/joohoi)) & Alexis Fernández ([@six2dez](https://github.com/six2dez)), Visma Red Team

## Troubleshooting [![Chat on Discord](https://img.shields.io/discord/433729817918308352.svg?logo=discord)](https://discord.gg/t7j6FeShKb)

If you need help with installation and/or usage of the tool, please join our [Discord server](https://discord.gg/t7j6FeShKb) where community members can best help you.

:stop_sign:   **Please avoid opening GitHub issues for support requests or questions!**

## Licensing [![License](https://img.shields.io/badge/license-apache%202-blue)](https://www.apache.org/licenses/LICENSE-2.0)

This program is free software: you can redistribute it and/or modify it under the terms of the [Apache license](LICENSE). OWASP Amass and any contributions are Copyright © by Jeff Foley 2017-2026. Some subcomponents have separate licenses.

![Network graph](https://github.com/owasp-amass/amass/blob/master/images/network_06092018.png "Amass Network Mapping")
