# Copyright © by Jeff Foley 2017-2026. All rights reserved.
# Use of this source code is governed by Apache 2 LICENSE that can be found in the LICENSE file.
# SPDX-License-Identifier: Apache-2.0

"""The CROWler beside the stack: ``./scripts/up --crowler``.

The CROWler (github.com/pzaino/thecrowler) is the heavier web crawler Amass
hands sites to (options.crowler in config/config.yaml). Its engine and API
are built from a pinned commit of its source with its own Dockerfiles, its
database is PostgreSQL in a container of its own, and its browser is the
image its maintainer publishes. Nothing of it listens on the host.

What this module does, in order:

1. fetches the CROWler's source and its integration configuration for Amass
   (github.com/pzaino/thecrowler-amass-integration), each at a pinned commit,
   into data/crowler;
2. writes the CROWler's config.yaml from that configuration, with the few
   settings Amass needs changed (OVERRIDES);
3. generates the CROWler's passwords and token secret in .env, once;
4. gives the CROWler an account for Amass, and stores the account encrypted
   in the Asset Database, where the engine finds it (CROWler username and
   CROWler password);
5. names the CROWler in config/config.yaml (options.crowler), unless a
   crowler section is there already.

It never prints a password, a hash or a secret.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import subprocess
import sys
from pathlib import Path

import _lifecycle as lifecycle

# The commits this stack was written against. CROWLER_SRC_SHA and
# CROWLER_CONFIG_SHA (environment or .env) name others.
CROWLER_REPOSITORY = "https://github.com/pzaino/thecrowler.git"
CROWLER_SHA = "c7d78f4853dc9df81c558fda7381c4e457453cfc"
INTEGRATION_REPOSITORY = "https://github.com/pzaino/thecrowler-amass-integration.git"
INTEGRATION_SHA = "e07a1c44bdd9c2b1dc91abafa314d31b8a6b4c97"

PROFILE = "crowler"
# The services of the profile, in the order they are started.
DATABASE = "crowler-db"
SERVICES = ["crowler-vdi", "crowler-engine", "crowler-api"]

# The CROWler crawls as many sites at once as it has browsers. CROWLER_BROWSERS
# in .env or the environment says how many: compose.yaml runs that many
# containers of its crowler-vdi service, and the CROWler's configuration gets
# an entry for each.
DEFAULT_BROWSERS = 4
MAX_BROWSERS = 8
# the name of the one browser the maintainer's configuration is written for
FIRST_BROWSER = "crowler-vdi-1"
BUILT = ["crowler-engine", "crowler-api"]

# The CROWler never removes a screenshot, and takes a new one of each site
# every run. Each start of the CROWler therefore removes the screenshots
# older than this many days from the crowler-images volume. A page marked
# with an image that is gone is shown without one. CROWLER_IMAGE_DAYS in .env
# or the environment says another number; 0 keeps every image.
DEFAULT_IMAGE_DAYS = 30
MAX_IMAGE_DAYS = 3650
# where the CROWler's engine has the volume, and the service that runs there
IMAGE_DIR = "/app/data/images"
ENGINE = "crowler-engine"

# The CROWler's database and the role its services use, as its integration
# configuration names them.
DATABASE_NAME = "SitesIndex"
# Amass's account at the CROWler. Its role may add and remove sources and
# read their pages, and may not administer accounts.
ACCOUNT = "amass"
ACCOUNT_ROLE = "admin"
# The data source the engine reads the account from.
DATA_SOURCE = "CROWler"

# What Amass asks of the CROWler in config/config.yaml.
API_URL = "http://crowler-api:8080"

# The settings changed in the maintainer's configuration, each as (section,
# key, the value it has there, the value written). A setting that is not
# found with that value stops the start: the configuration is not the one
# this was written against.
OVERRIDES = [
    # the browser's network log names the page each stored HTML belongs to
    ("crawler", "collect_events", "false", "true"),
    # pages are told apart by their HTML, not by their text alone
    ("crawler", "collect_content", "true", "false"),
    # Amass asks after a crawl by its status; no Events service runs here
    ("crawler", "create_event_when_done", "true", "false"),
    # a site's pages come in one answer, which takes longer than a minute
    ("api", "write_timeout", "60", "600"),
    # the pace: no images (nothing is read from them), and none of the
    # keyword and meta-tag extraction, which Amass does not read. The waits
    # (delay, interval) are left alone: the CROWler waits 3 seconds at least
    # whatever they say.
    ("crawler", "request_images", "true", "false"),
    ("crawler", "collect_keywords", "true", "false"),
    ("crawler", "collect_metatags", "true", "false"),
    # the reach: as deep as Amass's built-in crawler, and no cap on a site's
    # pages. The CROWler cuts each level's links to what is left of the cap
    # before it leaves out the ones it has read, so that a cap ends a crawl
    # of a site with a large menu at its first level. A site is bounded by
    # the CROWler's time for it instead (processing_timeout, 20 minutes),
    # and Amass keeps what was read by then.
    ("crawler", "max_depth", "3", "5"),
    ("crawler", "max_links", "100", "0"),
    # a screenshot of each site's start page, and of no other page: the
    # CROWler's engine writes it to its image storage (./data/images), which
    # compose.yaml keeps on the crowler-images volume that Amass reads
    ("crawler", "source_screenshot", "false", "true"),
]

# Where the Amass engine and the Explorer's server see the CROWler's
# screenshots: the crowler-images volume as compose.yaml mounts it for them.
IMAGES = "/crowler-images"

# What the crawler section this script adds to config/config.yaml says
# besides the address: a site's crawl may take a little longer than the
# CROWler's own time for one, and where the CROWler's screenshots are. It
# names no number of sites: Amass hands the CROWler every site as it finds
# it, and the CROWler queues them.
TUNING = (("wait", "25m"), ("images", IMAGES))

# What earlier versions of this script wrote into that section and this one
# takes back: the line is replaced by the value here, or removed for None.
RETIRED = {("sites", "1"): None, ("wait", "45m"): "25m"}

HASH = re.compile(r"^argon2id\$[A-Za-z0-9+/]+\$[A-Za-z0-9+/]+$")
BUILDER = re.compile(r"^FROM\s+(golang\S+)\s+AS\s+builder\s*$", re.IGNORECASE)
CONFIG_LINE = re.compile(r"^\s+crowler:\s*(#.*)?$")


def home() -> Path:
    return lifecycle.ROOT / "data" / "crowler"


def source_dir() -> Path:
    return home() / "src"


# --------------------------------------------------------------------------- #
# The toggle: flag > .env AMASS_CROWLER > off
# --------------------------------------------------------------------------- #
def resolve_enabled(flag) -> bool:
    """Whether the CROWler is started: as the flag says, else as the last run
    recorded in .env, else not. The answer is recorded."""
    if flag is None:
        enabled = lifecycle.is_truthy(lifecycle.read_dotenv_value("AMASS_CROWLER"))
    else:
        enabled = bool(flag)
    lifecycle.set_dotenv_values({"AMASS_CROWLER": "true" if enabled else "false"})
    set_profile(enabled)
    return enabled


def set_profile(enabled: bool) -> None:
    """Adds the profile to, or takes it from, COMPOSE_PROFILES in .env, so
    plain docker compose commands see the CROWler's services when it is on."""
    raw = lifecycle.read_dotenv_value("COMPOSE_PROFILES")
    profiles = [p.strip() for p in raw.split(",") if p.strip() and p.strip() != PROFILE]
    if enabled:
        profiles.append(PROFILE)
    lifecycle.set_dotenv_values({"COMPOSE_PROFILES": ",".join(profiles)})


# --------------------------------------------------------------------------- #
# Sources at pinned commits
# --------------------------------------------------------------------------- #
def git(directory: Path, *args: str) -> subprocess.CompletedProcess:
    return lifecycle.run(["git", "-C", str(directory)] + list(args), capture_output=True, text=True)


def checkout(repository: str, sha: str, directory: Path) -> None:
    """Makes directory a checkout of the repository at the commit, fetching
    that commit alone. A checkout already at the commit is left as it is."""
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        lifecycle.fail(f"{sha!r} is not a full commit ID (40 hexadecimal digits)")
    if (directory / ".git").is_dir() and git(directory, "rev-parse", "HEAD").stdout.strip() == sha:
        return
    if not lifecycle.have("git"):
        lifecycle.fail("git is required to fetch the CROWler's source")
    directory.mkdir(parents=True, exist_ok=True)
    if not (directory / ".git").is_dir():
        if git(directory, "init", "-q").returncode:
            lifecycle.fail(f"cannot make a Git checkout in {directory}")
    git(directory, "remote", "remove", "origin")
    steps = (("remote", "add", "origin", repository),
             ("fetch", "-q", "--depth", "1", "origin", sha),
             # the checkout is this script's own: what it changed in the last
             # commit's files (SOURCE_PATCHES, config.yaml) gives way
             ("checkout", "-q", "--force", "--detach", "FETCH_HEAD"))
    for step in steps:
        proc = git(directory, *step)
        if proc.returncode:
            lifecycle.fail(f"cannot fetch {repository} at {sha[:12]}: {proc.stderr.strip()}")
    print(f"Fetched {repository} at {sha[:12]}")


def fetch_sources() -> str:
    """Fetches the CROWler's source and its configuration for Amass, and
    returns the source's commit."""
    sha = lifecycle.resolve_setting("CROWLER_SRC_SHA", CROWLER_SHA)
    checkout(CROWLER_REPOSITORY, sha, source_dir())
    checkout(INTEGRATION_REPOSITORY, lifecycle.resolve_setting("CROWLER_CONFIG_SHA", INTEGRATION_SHA),
             home() / "integration")
    os.environ["CROWLER_SRC_SHA"] = sha
    return sha


# --------------------------------------------------------------------------- #
# Changes to the CROWler's source
# --------------------------------------------------------------------------- #
# Fields of the CROWler's Go structs that are read from JSON under another
# name than the one their data has, each as the file, the struct, the field,
# the name it has and the name it is given. They are changed in the checkout
# before it is built.
SOURCE_PATCHES = [
    # The browser's network log names a response's status "status". The
    # CROWler reads it as "statusCode", so it keeps 0 for every answer, and
    # Amass stores none of the pages' answers.
    ("pkg/crawler/types.go", "LogResponseInfo", "StatusCode", "statusCode", "status"),
]


def retag(text: str, struct: str, field: str, old: str, new: str) -> str:
    """Returns Go source in which the struct's field is read from JSON under
    the name new in place of old. Source that already reads it under new is
    returned as it is. It fails when the struct, or the field under one of
    the two names, is not found: the source is not the one this was written
    for."""
    body = re.search(r"(?ms)^type " + re.escape(struct) + r" struct \{\n(.*?)^\}", text)
    if not body:
        raise ValueError(f"struct {struct} not found")
    tagged = re.compile(r'(?m)^(\s+' + re.escape(field) + r'\s+\S+\s+`json:")([^",`]+)((?:,[^"`]*)?"`)')
    found = tagged.findall(body.group(1))
    if len(found) != 1:
        raise ValueError(f"{struct}.{field} found {len(found)} times with a JSON name, expected once")
    if found[0][1] == new:
        return text
    if found[0][1] != old:
        raise ValueError(f"{struct}.{field} is read as {found[0][1]!r}, expected {old!r}")
    changed = tagged.sub(lambda m: m.group(1) + new + m.group(3), body.group(1), count=1)
    return text[:body.start(1)] + changed + text[body.end(1):]


# What this stack adds to the CROWler: its rulesets and the plugins they call,
# kept in this repository and copied into the checkout before it is built
# (the CROWler's Dockerfiles take rules/ and plugins/ into its images).
ADDED = (("rules", "*.json"), ("plugins", "*.js"))


def added_dir() -> Path:
    return lifecycle.ROOT / "crowler"


def install_added() -> None:
    """Copies this stack's rulesets and plugins into the CROWler's checkout.
    A file is written only when it is new or has changed, so a start that
    changes nothing rebuilds nothing."""
    for folder, pattern in ADDED:
        target = source_dir() / folder
        for src in sorted((added_dir() / folder).glob(pattern)):
            target.mkdir(parents=True, exist_ok=True)
            dst = target / src.name
            if not dst.is_file() or dst.read_bytes() != src.read_bytes():
                dst.write_bytes(src.read_bytes())


def patch_source() -> None:
    """Applies SOURCE_PATCHES to the CROWler's checkout."""
    for path, struct, field, old, new in SOURCE_PATCHES:
        target = source_dir() / path
        if not target.is_file():
            lifecycle.fail(f"the CROWler's source has no {path}. "
                           "CROWLER_SRC_SHA names source this stack was not written for.")
        text = target.read_text()
        try:
            patched = retag(text, struct, field, old, new)
        except ValueError as err:
            lifecycle.fail(f"{path}: {err}. CROWLER_SRC_SHA names source this stack was not written for.")
        if patched != text:
            target.write_text(patched)


# --------------------------------------------------------------------------- #
# The CROWler's configuration
# --------------------------------------------------------------------------- #
def override(text: str, section: str, key: str, old: str, new: str) -> str:
    """Returns the configuration with one setting of a top-level section
    changed from old to new. The setting is a line of the section's own
    (indented by two spaces), and must be there exactly once with the old
    value; a comment after the value is kept."""
    lines = text.split("\n")
    inside, found = False, []
    setting = re.compile(r"^  " + re.escape(key) + r":\s*(\"[^\"]*\"|\S+)(\s+#.*)?\s*$")
    for i, line in enumerate(lines):
        if re.match(r"^[A-Za-z_]", line):
            inside = line.startswith(section + ":")
            continue
        if inside and setting.match(line):
            found.append(i)
    if len(found) != 1:
        raise ValueError(f"{section}.{key} is set {len(found)} times in the CROWler's configuration, not once")
    m = setting.match(lines[found[0]])
    if m.group(1) == new:
        return text
    if m.group(1) != old:
        raise ValueError(f"{section}.{key} is {m.group(1)} in the CROWler's configuration, not {old}")
    lines[found[0]] = f"  {key}: {new}" + (m.group(2) or "")
    return "\n".join(lines)


def browsers() -> int:
    """How many browsers the CROWler crawls with (CROWLER_BROWSERS)."""
    raw = lifecycle.resolve_setting("CROWLER_BROWSERS", str(DEFAULT_BROWSERS)).strip()
    if not raw.isdigit() or not 1 <= int(raw) <= MAX_BROWSERS:
        lifecycle.fail(f"CROWLER_BROWSERS is {raw!r}. It is how many browsers the CROWler crawls with, "
                       f"a whole number from 1 to {MAX_BROWSERS}.")
    return int(raw)


def image_days() -> int:
    """How many days the CROWler's screenshots are kept (CROWLER_IMAGE_DAYS);
    0 keeps them all."""
    raw = lifecycle.resolve_setting("CROWLER_IMAGE_DAYS", str(DEFAULT_IMAGE_DAYS)).strip()
    if not raw.isdigit() or int(raw) > MAX_IMAGE_DAYS:
        lifecycle.fail(f"CROWLER_IMAGE_DAYS is {raw!r}. It is how many days the CROWler's screenshots are kept, "
                       f"a whole number from 0 (keep them all) to {MAX_IMAGE_DAYS}.")
    return int(raw)


def prune_command(days: int) -> list:
    """What removes the screenshots older than days days, run in the
    CROWler's engine container, which owns them: only files of the images
    folder itself that are named as the CROWler names a screenshot. find
    counts whole days, and +N is more than N of them."""
    return ["find", IMAGE_DIR, "-maxdepth", "1", "-type", "f", "-name", "s*-*.png",
            "-mtime", f"+{days - 1}", "-delete"]


def prune_images(base, days: int) -> None:
    """Removes the CROWler's screenshots older than days days; with 0, none.
    A start never fails over it: what went wrong is said, and the images
    stay."""
    if days < 1:
        return
    done = lifecycle.run(base + ["exec", "-T", ENGINE] + prune_command(days), stdout=subprocess.DEVNULL,
                         stderr=subprocess.PIPE, text=True)
    if done.returncode:
        why = (done.stderr or "").strip().splitlines()
        print(f"The CROWler's screenshots older than {days} days could not be removed"
              + (f": {why[-1]}" if why else "."))


def browser_hosts(count: int) -> list:
    """The names the CROWler reaches its browsers by: those of the containers
    Compose runs for the crowler-vdi service, <project>-crowler-vdi-<n>."""
    project = lifecycle.resolve_setting("AMASS_NAMESPACE", "amass").strip() or "amass"
    return [f"{project}-crowler-vdi-{n}" for n in range(1, count + 1)]


def with_browsers(text: str, hosts: list) -> str:
    """Returns the configuration with one entry in its vdi section for each
    of hosts: the maintainer's one entry, reached at the first host, and a
    copy of it for each further host under a name of its own. It fails when
    the section is not the one entry that this was written for."""
    lines = text.split("\n")
    starts = [i for i, line in enumerate(lines) if re.match(r"^vdi:\s*(#.*)?$", line)]
    if len(starts) != 1:
        raise ValueError(f"vdi: found {len(starts)} times as a top-level section, expected once")
    end = next((i for i in range(starts[0] + 1, len(lines)) if re.match(r"^[^\s#]", lines[i])), len(lines))
    items = [i for i in range(starts[0] + 1, end) if re.match(r"^  - ", lines[i])]
    if len(items) != 1:
        raise ValueError(f"vdi: holds {len(items)} entries, expected the one for {FIRST_BROWSER}")
    last = max(i for i in range(items[0], end) if lines[i].strip() and not lines[i].strip().startswith("#"))
    host = re.compile(r"^(\s+host:\s*)" + re.escape(FIRST_BROWSER) + r"\s*$")
    name = re.compile(r"^(\s+name:\s*)" + re.escape(FIRST_BROWSER) + r"\s*$")
    entry = lines[items[0]:last + 1]
    if sum(1 for line in entry if host.match(line)) != 1 or sum(1 for line in entry if name.match(line)) != 1:
        raise ValueError(f"vdi: its entry does not name {FIRST_BROWSER} as its host and its name")

    def named(n: int, source: list) -> list:
        # the entry for the nth browser: its host, and its name in the
        # maintainer's form
        return [name.sub(lambda m: f"{m.group(1)}crowler-vdi-{n}", host.sub(lambda m: m.group(1) + hosts[n - 1], line))
                for line in source]

    settings = [line for line in entry if line.strip() and not line.strip().startswith("#")]
    more = []
    for n in range(2, len(hosts) + 1):
        more += named(n, settings)
    return "\n".join(lines[:items[0]] + named(1, entry) + more + lines[last + 1:])


# Where the maintainer's configuration looks for plugins, and what it must
# say for any to be loaded: the CROWler reads each path as a file pattern,
# and a directory matches no file.
PLUGINS_PATH = ('- "./plugins/"', '- "./plugins/*.js"')


def with_plugins(text: str) -> str:
    """Returns the configuration with its plugins section's one local path
    naming the plugin files in place of their directory. A configuration
    that already names them is returned as it is. It fails when the section
    or the path is not as this was written for."""
    old, new = PLUGINS_PATH
    lines = text.split("\n")
    starts = [i for i, line in enumerate(lines) if re.match(r"^plugins:\s*(#.*)?$", line)]
    if len(starts) != 1:
        raise ValueError(f"plugins: found {len(starts)} times as a top-level section, expected once")
    end = next((i for i in range(starts[0] + 1, len(lines)) if re.match(r"^[^\s#]", lines[i])), len(lines))
    section = range(starts[0] + 1, end)
    if any(lines[i].strip() == new for i in section):
        return text
    found = [i for i in section if lines[i].strip() == old]
    if len(found) != 1:
        raise ValueError(f"plugins: the path {old[2:]} found {len(found)} times, expected once")
    lines[found[0]] = lines[found[0]].replace(old, new)
    return "\n".join(lines)


def configuration(base: str, hosts: list) -> str:
    """The CROWler's config.yaml: the maintainer's configuration for Amass
    with OVERRIDES applied, a browser entry for each of hosts, as many
    sites crawled at once as there are browsers, and a plugins path that
    loads this stack's plugins."""
    text = base
    for section, key, old, new in OVERRIDES + [("crawler", "max_sources", "1", str(len(hosts)))]:
        text = override(text, section, key, old, new)
    return with_plugins(with_browsers(text, hosts))


def write_configuration() -> None:
    """Writes config.yaml into the CROWler's source, where its Dockerfiles
    take it from. It holds no secret: those are read from the environment."""
    base = home() / "integration" / "config.yaml"
    if not base.is_file():
        lifecycle.fail(f"the CROWler's configuration for Amass has no config.yaml ({base})")
    try:
        text = configuration(base.read_text(), browser_hosts(browsers()))
    except ValueError as err:
        lifecycle.fail(f"{err}. CROWLER_CONFIG_SHA names a configuration this stack was not written for.")
    target = source_dir() / "config.yaml"
    if not target.exists() or target.read_text() != text:
        target.write_text(text)


# --------------------------------------------------------------------------- #
# Passwords and the token secret, generated once in .env
# --------------------------------------------------------------------------- #
def ensure_secrets() -> None:
    """Generates, in .env, what is not set there or in the environment: the
    passwords of the CROWler's database and the secret its API signs tokens
    with. A value begins with a letter, so the CROWler's configuration never
    reads it as a number."""
    missing = {}
    for key in ("CROWLER_POSTGRES_PASSWORD", "CROWLER_DB_PASSWORD", "CROWLER_HMAC_SECRET"):
        if not lifecycle.resolve_setting(key):
            missing[key] = "c" + secrets.token_hex(32)
    if missing:
        lifecycle.set_dotenv_values(missing)
        print("Generated in .env: " + ", ".join(sorted(missing)))


# --------------------------------------------------------------------------- #
# Amass's account at the CROWler
# --------------------------------------------------------------------------- #
def psql(base, sql: str) -> subprocess.CompletedProcess:
    """Runs SQL, given on standard input, in the CROWler's database."""
    return lifecycle.run(base + ["exec", "-T", DATABASE, "psql", "-X", "-At", "-v", "ON_ERROR_STOP=1",
                                 "-U", "postgres", "-d", DATABASE_NAME], input=sql, capture_output=True, text=True)


def account_seeded(base) -> bool:
    proc = psql(base, f"SELECT count(*) FROM Users u JOIN UserRoles ur ON ur.user_id = u.user_id "
                      f"JOIN AuthRoles r ON r.role_id = ur.role_id WHERE u.username = '{ACCOUNT}' "
                      f"AND r.name = '{ACCOUNT_ROLE}' AND NOT u.disabled AND u.deleted_at IS NULL "
                      f"AND u.password_hash IS NOT NULL;")
    if proc.returncode:
        lifecycle.fail("the CROWler's database could not be asked for Amass's account:\n" + proc.stderr.strip())
    return proc.stdout.strip() == "1"


def account_stored(base) -> bool:
    """Whether the encrypted store holds the account's name and password
    (never their values)."""
    proc = lifecycle.run(base + ["run", "--rm", "-T", "secrets", "list", "-format", "json"],
                         capture_output=True, text=True)
    if proc.returncode:
        lifecycle.fail("the stored credentials could not be listed:\n" + proc.stderr.strip())
    try:
        entries = json.loads(proc.stdout or "[]") or []
    except json.JSONDecodeError:
        lifecycle.fail("the stored credentials could not be read")
    fields = {e.get("field", "") for e in entries
              if e.get("source", "").lower() == DATA_SOURCE.lower() and e.get("set") != lifecycle.MODEL_KEY_SET}
    return {"username", "password"} <= fields


def builder_image() -> str:
    """The Go image the CROWler's own Dockerfile builds with."""
    dockerfile = source_dir() / "Dockerfile.thecrowler"
    for line in dockerfile.read_text().splitlines() if dockerfile.is_file() else []:
        m = BUILDER.match(line.strip())
        if m:
            return m.group(1)
    lifecycle.fail("the CROWler's Dockerfile names no Go image to hash a password with")


def hash_password(password: str, project: str) -> str:
    """The CROWler's hash of a password, made by the CROWler's own code (its
    hashpw helper) in a throwaway container. The password goes in on standard
    input and is not written anywhere."""
    proc = lifecycle.run(
        ["docker", "run", "--rm", "-i", "-e", "CGO_ENABLED=0",
         "-v", f"{source_dir()}:/src:ro", "-v", f"{project}-crowler-gomod:/go/pkg/mod", "-w", "/src",
         builder_image(), "go", "run", "-buildvcs=false", "./tests/integration/infoseed-compose/hashpw"],
        input=password + "\n", capture_output=True, text=True)
    value = proc.stdout.strip()
    if proc.returncode or not HASH.match(value):
        lifecycle.fail("the CROWler's password hash could not be made:\n" + proc.stderr.strip()[-2000:])
    return value


def store_account(base, password: str) -> None:
    for field, value in (("username", ACCOUNT), ("password", password)):
        proc = lifecycle.run(base + ["run", "--rm", "-T", "secrets", "set", DATA_SOURCE, field],
                             input=value + "\n", capture_output=True, text=True)
        if proc.returncode:
            lifecycle.fail(f"the CROWler {field} could not be stored:\n" + proc.stderr.strip())


def ensure_account(base, project: str) -> None:
    """Gives the CROWler an account for Amass and stores it for the engine,
    unless both are there already. The password is made here, known to
    nobody, and replaced whenever either side has lost it."""
    if account_seeded(base) and account_stored(base):
        return
    print("Giving the CROWler an account for Amass (the first time takes a minute)...")
    password = secrets.token_urlsafe(32)
    hashed = hash_password(password, project)
    proc = psql(base, f"""
INSERT INTO Users (username, password_hash, disabled) VALUES ('{ACCOUNT}', '{hashed}', FALSE)
ON CONFLICT (username) DO UPDATE SET password_hash = EXCLUDED.password_hash, disabled = FALSE, deleted_at = NULL;
DELETE FROM UserRoles WHERE user_id = (SELECT user_id FROM Users WHERE username = '{ACCOUNT}');
INSERT INTO UserRoles (user_id, role_id)
SELECT u.user_id, r.role_id FROM Users u, AuthRoles r WHERE u.username = '{ACCOUNT}' AND r.name = '{ACCOUNT_ROLE}'
ON CONFLICT DO NOTHING;
""")
    if proc.returncode:
        lifecycle.fail("Amass's account could not be written to the CROWler's database:\n" + proc.stderr.strip())
    store_account(base, password)
    print(f"The account is stored encrypted for the engine ({DATA_SOURCE} username, {DATA_SOURCE} password).")


# --------------------------------------------------------------------------- #
# Whether Amass is told to use the CROWler
# --------------------------------------------------------------------------- #
def configured() -> bool:
    """Whether config/config.yaml has a crowler section that is not
    commented out."""
    config = lifecycle.ROOT / "config" / "config.yaml"
    if not config.exists():
        return False
    return any(CONFIG_LINE.match(line) for line in config.read_text().splitlines())


OPTIONS_LINE = re.compile(r"^options:\s*(#.*)?$")


def with_crowler(text: str) -> str:
    """Returns a configuration with a crowler section added to its options,
    naming the CROWler beside this stack, and everything else as it was. It
    returns "" for a configuration whose options are not a section it can add
    a line to (written on one line)."""
    lines = text.split("\n")
    at = next((i for i, line in enumerate(lines) if line.startswith("options:")), None)
    if at is None:
        # no options yet: a section of their own at the end
        return text.rstrip("\n") + "\n\noptions:\n" + "\n".join(section("  ")) + "\n"
    if not OPTIONS_LINE.match(lines[at]):
        return ""
    # indented as the options already there are
    indent = "  "
    for line in lines[at + 1:]:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        m = re.match(r"^( +)\S", line)
        if m:
            indent = m.group(1)
        break
    return "\n".join(lines[:at + 1] + section(indent) + lines[at + 1:])


MARKER = "# ./scripts/up --crowler; remove these lines to stop using it."


def section(indent: str):
    return [f"{indent}# The CROWler beside this stack, the heavier web crawler. Added by",
            f"{indent}{MARKER}",
            f"{indent}crowler:",
            f'{indent}{indent}url: "{API_URL}"',
            f"{indent}{indent}allow_http: true"] + [f"{indent}{indent}{key}: {value}" for key, value in TUNING]


def tuned(text: str) -> str:
    """Returns a configuration whose crowler section, when it is the one
    this script added, has each setting of TUNING that it does not set
    itself, and none of the lines an earlier version of the script wrote
    that this one takes back (RETIRED). Any other setting of the section,
    and any other configuration, is returned as it is."""
    lines = text.split("\n")
    for i, line in enumerate(lines):
        if line.strip() != MARKER or i + 1 >= len(lines) or not CONFIG_LINE.match(lines[i + 1]):
            continue
        outer = len(lines[i + 1]) - len(lines[i + 1].lstrip())
        end = i + 2
        while end < len(lines) and lines[end].strip() and len(lines[end]) - len(lines[end].lstrip()) > outer:
            end += 1
        block = lines[i + 2:end]
        if not block:
            return text
        indent = re.match(r"^(\s*)", block[0]).group(1)
        kept = []
        for b in block:
            setting = re.match(r"^\s+(\w+):\s*(\S+)\s*$", b)
            if setting and setting.groups() in RETIRED:
                if RETIRED[setting.groups()] is not None:
                    kept.append(f"{indent}{setting.group(1)}: {RETIRED[setting.groups()]}")
                continue
            kept.append(b)
        missing = [f"{indent}{key}: {value}" for key, value in TUNING
                   if not any(re.match(r"^\s+" + key + r":", b) for b in kept)]
        return "\n".join(lines[:i + 2] + kept + missing + lines[end:])
    return text


def configure() -> None:
    """Tells Amass to use the CROWler: adds the crowler section to
    config/config.yaml unless one is there, which is left as it is (it may
    name a CROWler of the user's own). Nothing else in the file changes."""
    config = lifecycle.ROOT / "config" / "config.yaml"
    if configured():
        text = config.read_text()
        if tuned(text) != text:
            config.write_text(tuned(text))
            print("The CROWler is running. The crowler section this script added to config/config.yaml was "
                  "brought up to date: " + " and ".join(f"{key}: {value}" for key, value in TUNING)
                  + ", and no cap on the sites handed over.")
            return
        print("The CROWler is running. config/config.yaml already has a crowler section, left as it is.")
        return
    added = with_crowler(config.read_text()) if config.exists() else ""
    if not added:
        print("The CROWler is running, but config/config.yaml could not be given a crowler section.")
        print("Add under options:")
        print("\n".join(section("  ")[2:]))
        return
    config.write_text(added)
    print(f"The CROWler is running, and config/config.yaml now names it (options.crowler, {API_URL}).")
    print("Active enumerations started from now on hand it sites; nothing needs a restart.")


# --------------------------------------------------------------------------- #
# Entry points for up
# --------------------------------------------------------------------------- #
def prepare() -> None:
    """What must be in place before Compose reads the CROWler's services:
    the sources with this stack's changes, the configuration and the
    secrets."""
    fetch_sources()
    patch_source()
    install_added()
    write_configuration()
    ensure_secrets()


def start(base) -> None:
    """Builds and starts the CROWler. The stack's database must be up: the
    account is stored there."""
    base = base + ["--profile", PROFILE]
    days = image_days()
    project = lifecycle.compose_config_json(base).get("name", "amass")
    print("Building the CROWler's engine and API from source (the first build takes several minutes)...")
    lifecycle.run(base + ["build"] + BUILT, check=True)
    print("Starting the CROWler's database...")
    lifecycle.run(base + ["up", "-d", "--wait", "--wait-timeout", "300", DATABASE], check=True)
    ensure_account(base, project)
    print(f"Starting the CROWler's engine and API, and its {browsers()} browsers (CROWLER_BROWSERS)...")
    lifecycle.run(base + ["up", "-d", "--wait", "--wait-timeout", "600"] + SERVICES, check=True)
    prune_images(base, days)
    configure()


def stop(base) -> None:
    """Stops the CROWler's containers when it was turned off, leaving its
    database's volume."""
    lifecycle.run(base + ["--profile", PROFILE, "stop", DATABASE] + SERVICES,
                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


if __name__ == "__main__":
    sys.exit("run ./scripts/up --crowler")
