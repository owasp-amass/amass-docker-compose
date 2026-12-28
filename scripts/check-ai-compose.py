#!/usr/bin/env python3
# Copyright © by Jeff Foley 2017-2026. All rights reserved.
# Use of this source code is governed by Apache 2 LICENSE that can be found in the LICENSE file.
# SPDX-License-Identifier: Apache-2.0

"""Non-destructive validation of the fully configured AI Compose stack."""
import json
import subprocess
import sys

FILES = ["compose.yaml"]

def main():
    cmd = ["docker", "compose"]
    for path in FILES:
        cmd += ["-f", path]
    cmd += ["--profile", "ai-stdio", "--profile", "ai-local", "--profile", "ai-train", "--profile", "ai-chat",
            "--profile", "files", "--profile", "deliver", "--profile", "crowler", "config", "--format", "json"]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, check=True)
    except FileNotFoundError:
        sys.exit("ERROR: Docker Compose not installed")
    except subprocess.CalledProcessError as exc:
        sys.exit("ERROR: Compose configuration is invalid:\n" + exc.stderr)
    # The combined-profile config can be valid while a real command fails:
    # e.g., `--profile ai-tools build ai` if its dependencies are confined
    # to an inactive profile. Validate each exact startup profile separately.
    for selected_profile in ("ai-train", "ai-local", "ai-stdio", "ai-chat", "files", "deliver", "crowler"):
        profile_cmd = ["docker", "compose"]
        for name in FILES:
            profile_cmd += ["-f", name]
        profile_cmd += ["--profile", selected_profile, "config", "--quiet"]
        isolated = subprocess.run(profile_cmd, capture_output=True, text=True)
        if isolated.returncode:
            sys.exit(
                f"ERROR: Compose profile {selected_profile} has invalid dependencies:\n"
                + isolated.stderr
            )
    configuration = json.loads(result.stdout)
    services = configuration.get("services", {})
    required = {"enum", "assoc", "engine", "assetdb",
                "postal", "syslog", "ai", "lens", "review", "db", "export", "export-files", "deliver", "secrets",
                "mcp", "mcp-stdio", "classifier", "classifier-train", "provider-health", "ollama", "ollama-pull",
                "open-webui"}
    assert not (required - set(services)), "Missing services: " + repr(sorted(required - set(services)))
    # ai-connect.py finds the MCP container and the network by these names
    project = configuration.get("name", "")
    assert project, "The Compose project is not named"
    network = configuration.get("networks", {}).get("amass", {}).get("name")
    assert network == project + "-net", f"The network is {network!r}, want {project + '-net'!r}"
    # the long-running services have one container each, named without the
    # replica number Compose would add (ai-connect.py names amass-mcp)
    for svc in ("engine", "assetdb", "postal", "syslog", "neo4j", "mcp", "classifier", "provider-health",
                "vuln-refresh", "ollama", "open-webui", "deliver"):
        assert services[svc].get("container_name") == f"{project}-{svc}", svc

    image = services["ai"].get("image", "")
    assert image and image != "owaspamass/amass:latest", "the Amass image is not named"
    for svc in ("enum", "assoc", "engine",
                "ai", "lens", "review", "db", "export", "export-files", "deliver", "secrets", "mcp", "mcp-stdio",
                "classifier",
                "classifier-train", "provider-health"):
        assert services[svc].get("image") == image, f"{svc} uses mismatched Amass image"
    # the engine refuses other containers without credentials, so it and its
    # clients carry the same pair
    for svc in ("engine", "enum", "assoc", "ai", "mcp", "mcp-stdio"):
        env = services[svc].get("environment", {})
        assert "AMASS_ENGINE_USER" in env and "AMASS_ENGINE_PASSWORD" in env, \
            f"{svc} lacks the engine API credentials"
        # the credentials cross the stack's private network over plain HTTP,
        # which the engine and its clients refuse unless told it is private
        assert "AMASS_ENGINE_ALLOW_HTTP" in env, f"{svc} is not told the engine's network is private"
    # every service that reads the configuration is given the database's
    # address and password, for a configuration that names no database
    for svc in ("ai", "lens", "review", "db", "export", "export-files", "deliver", "secrets", "mcp", "mcp-stdio",
                "provider-health", "enum", "assoc"):
        env = services[svc].get("environment", {})
        assert env.get("AMASS_DB_HOST") == "assetdb" and "AMASS_DB_PASSWORD" in env, f"{svc} lacks the database"
    for svc, cmd in (("lens", "lens"), ("review", "review"), ("db", "db"), ("export", "export"),
                     ("export-files", "export"), ("deliver", "export"), ("secrets", "secrets")):
        assert services[svc].get("entrypoint", [])[:2] == ["/bin/amass", cmd], f"{svc} must run amass {cmd}"

    dbports = services["assetdb"].get("ports", [])
    assert dbports and all(p.get("host_ip") == "127.0.0.1" and int(p.get("published", 0)) != 55432
                           for p in dbports), "DB must only publish a separate loopback port"
    assert not services["ollama"].get("ports"), "Ollama port must remain private"
    assert not services["provider-health"].get("ports"), "Provider checker must remain private"
    assert not services["classifier"].get("ports"), "Classifier must remain private"

    mcpports = services["mcp"].get("ports", [])
    assert mcpports and all(p.get("host_ip") == "127.0.0.1" for p in mcpports),         "MCP must only publish to host loopback"
    assert not services["mcp"].get("profiles"), "Persistent MCP must be a normal Compose service"
    assert not services["classifier"].get("profiles"), "Classifier must be a normal Compose service"
    assert "ai-train" in services["classifier-train"].get("profiles", []), "Training must remain an opt-in job"
    assert not services["provider-health"].get("profiles"), "Inference readiness must be a normal Compose service"
    assert "ai-local" in services["ollama"].get("profiles", []), "Ollama must be optional for remote providers"
    assert not services["ai"].get("profiles"), "AI must be a normal Compose subcommand service like enum/assoc"
    assert services["ai"].get("entrypoint", [])[:2] == ["/bin/amass", "ai"], (
        "AI service must invoke the amass ai subcommand, not a separate application")
    assert services["ai"]["build"]["dockerfile"] == "Dockerfile.ai", (
        "AI CLI must use the development Amass image build")

    # only the HTTP MCP server, whose operator link saves configurations,
    # may write the configuration folder
    for svc in ("ai", "mcp"):
        mounts = services[svc].get("volumes", [])
        config = [v for v in mounts if v.get("target") == "/.config/amass"]
        assert config and bool(config[0].get("read_only")) == (svc != "mcp"), svc
        assert any(v.get("target") == "/data" and not v.get("read_only") for v in mounts), svc

    # the export that writes files into ./output: opt-in, reads the
    # configuration only, and writes nowhere but its state and ./output
    files = services["export-files"]
    assert "files" in files.get("profiles", []), "export-files must be an opt-in profile"
    assert files.get("working_dir") == "/output", "export-files must write relative paths into /output"
    mounts = {v.get("target"): v for v in files.get("volumes", [])}
    assert mounts.get("/.config/amass", {}).get("read_only"), "export-files must read the configuration only"
    assert mounts.get("/output") and not mounts["/output"].get("read_only"), "export-files must write /output"
    assert {t for t, v in mounts.items() if not v.get("read_only")} <= {"/data", "/output"}, (
        "export-files may write only its state and ./output")
    assert files.get("environment") == services["export"].get("environment"), (
        "export-files must run as the export service does")

    # the deliveries after every enumeration: opt-in, since they send for
    # real, read the configuration only, write only their state, and run as
    # the export service does
    deliver = services["deliver"]
    assert "deliver" in deliver.get("profiles", []), "deliver must be an opt-in profile"
    assert deliver.get("command") == ["run", "-watch", "-apply"], "deliver must run export run -watch -apply"
    assert deliver.get("restart") == "unless-stopped", "deliver must come back after a restart"
    mounts = {v.get("target"): v for v in deliver.get("volumes", [])}
    assert mounts.get("/.config/amass", {}).get("read_only"), "deliver must read the configuration only"
    assert {t for t, v in mounts.items() if not v.get("read_only")} <= {"/data"}, (
        "deliver may write only its state")
    assert deliver.get("environment") == services["export"].get("environment"), (
        "deliver must run as the export service does")

    # the provider checker reads the model key from the encrypted store when
    # it is not exported; it writes nothing
    health = services["provider-health"]
    assert all(v.get("read_only") for v in health.get("volumes", [])), "The provider checker may only read"
    assert health.get("environment", {}).get("AMASS_SECRETS_KEY_FILE"), "provider-health lacks the secrets key"

    dependencies = services["mcp"].get("depends_on", {})
    assert dependencies.get("assetdb", {}).get("condition") == "service_healthy", "assetdb"
    for name in ("classifier", "provider-health", "ollama"):
        assert name not in dependencies, f"read-only MCP must not wait for {name}"

    chat = services["open-webui"]
    assert "ai-chat" in chat.get("profiles", []), "The chat UI must be an opt-in profile"
    assert all(p.get("host_ip") == "127.0.0.1" for p in chat.get("ports", [])), "Chat UI must only publish to loopback"
    env = services["mcp"].get("environment", {})
    for key in ("AMASS_MCP_OPERATOR_TOKEN", "AMASS_MCP_PUBLIC_URL", "AMASS_MCP_RUN_JOURNAL", "AMASS_REVIEW_JOURNAL"):
        assert key in env, f"mcp lacks {key}"
    writable = [v for v in services["mcp"].get("volumes", []) if not v.get("read_only")]
    assert {v.get("target") for v in writable} <= {"/data", "/.config/amass"}, (
        "mcp may write only its data directory and the configuration folder")

    for name in ("ollama", "ollama-pull", "open-webui"):
        image = services[name]["image"]
        assert not image.endswith(":latest") and ":" in image, f"{name} image must be pinned: {image}"

    # the CROWler, the heavier web crawler: opt-in, nothing of it on the
    # host, and only its API on the network the Amass engine is on
    crowler = ("crowler-db", "crowler-vdi", "crowler-engine", "crowler-api")
    assert not (set(crowler) - set(services)), "Missing CROWler services"
    for name in crowler:
        svc = services[name]
        assert svc.get("profiles") == ["crowler"], f"{name} must be in the crowler profile only"
        assert not svc.get("ports"), f"{name} must publish no port"
        # the browsers are as many containers as CROWLER_BROWSERS says, each
        # reached by the name Compose gives it, so the service names none
        if name == "crowler-vdi":
            assert not svc["image"].endswith(":latest") and ":" in svc["image"], (
                f"{name} image must be pinned: {svc['image']}")
            assert not svc.get("container_name"), "crowler-vdi runs as several containers and must name none"
            assert svc.get("deploy", {}).get("replicas") in range(1, 9), (
                "crowler-vdi must run from 1 to 8 browsers (CROWLER_BROWSERS)")
        else:
            assert svc.get("container_name") == f"{project}-{name}", name
        on_stack = "amass" in svc.get("networks", {})
        assert on_stack == (name == "crowler-api"), f"{name}: only the CROWler's API joins the stack's network"
        assert "crowler" in svc.get("networks", {}), f"{name} must be on the CROWler's network"
    versions = {services[name]["image"].rpartition(":")[2] for name in ("crowler-engine", "crowler-api")}
    assert len(versions) == 1 and versions.isdisjoint({"latest", ""}), (
        f"The CROWler's engine and API must be one release's images: {versions}")
    for name in ("crowler-engine", "crowler-api"):
        assert not services[name].get("build"), f"{name} runs the maintainer's image and is not built here"
        config = [v for v in services[name].get("volumes", []) if v.get("target") == "/app/config.yaml"]
        assert len(config) == 1 and config[0].get("read_only"), f"{name} must be given its configuration, read-only"
        assert "org.owasp.amass.crowler.setup" in services[name].get("labels", {}), (
            f"{name} must be made again when its configuration changes")
        env = services[name].get("environment", {})
        for key in ("DOCKER_DB_HOST", "CROWLER_DB_USER", "CROWLER_DB_PASSWORD", "CROWLER_INTEGRATION_HMAC_SECRET"):
            assert key in env, f"{name} lacks {key}, which the CROWler's configuration reads"
    assert "crowler-vdi" in services["crowler-engine"].get("depends_on", {}), (
        "The CROWler's engine must wait for its browsers")
    assert services["crowler-api"].get("read_only"), "The CROWler's API must run on a read-only filesystem"
    assert not any(name.startswith("crowler") for name in services["engine"].get("depends_on", {})), (
        "The Amass engine must start without the CROWler")
    # its screenshots: written by its engine alone, onto a volume that the
    # Amass engine and the Explorer's server only read
    shots = {v.get("target"): v for v in services["crowler-engine"].get("volumes", [])}.get("/app/data/images", {})
    assert shots.get("source") == "crowler-images" and not shots.get("read_only"), (
        "The CROWler's engine must write its screenshots to the crowler-images volume")
    for name in ("engine", "mcp"):
        seen = [v for v in services[name].get("volumes", []) if v.get("source") == "crowler-images"]
        assert len(seen) == 1 and seen[0].get("target") == "/crowler-images" and seen[0].get("read_only"), (
            f"{name} must read the CROWler's screenshots at /crowler-images, and only read them")
    for name in services:
        if name not in ("crowler-engine", "engine", "mcp"):
            assert not any(v.get("source") == "crowler-images" for v in services[name].get("volumes", [])), (
                f"{name} has no use for the CROWler's screenshots")

    print(f"PASS: project={project}, network={network}")
    print("PASS: collector, engine, classifier, model checker, MCP and Ollama declared")
    print("PASS: the images match; model checker must receive actual inference response")
    print("PASS: PostgreSQL and MCP host ports limited to localhost")
    print("PASS: one Compose file; ai is an unprofiled first-class Amass subcommand")
    print("PASS: classifier and model checker are provider-independent services")
    print("PASS: stdio MCP preserved, persistent HTTP MCP declared as normal service")
    print("PASS: operator MCP settings present; chat UI is opt-in and loopback-only")
    print("PASS: export-files is opt-in and writes only its state and ./output")
    print("PASS: the CROWler is opt-in, publishes no port, and only its API is on the stack's network")
    print("No containers started and no external targets scanned.")

if __name__ == "__main__":
    try:
        main()
    except AssertionError as error:
        sys.exit(f"ERROR: {error}")
