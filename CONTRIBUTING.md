# Contributing to EcoFlow Exporter

For installation and daily operation, start with the [quick start](README.md#quick-start). To report a collection problem, follow the [troubleshooting guide](docs/troubleshooting.md) and note the running version, device model, region, collection state and time of the failure. Redact identifying information before sharing any output.

## Where to start

The CLI entry point is [exporter.py](exporter.py). Its runtime modules live in [ecoflow_exporter/](ecoflow_exporter/), with exporter tests in [tests/](tests/). The [Mac probe](probe/ecoflow-wifi-cloud-probe/) keeps its own tests alongside the tool. Both use the package’s protocol and recovery modules and the same [vendor/](vendor/) schema.

The detailed engineering notes are in Traditional Chinese. Check the [changelog](CHANGELOG.md) for release boundaries.

| Question | Guide |
|---|---|
| How do scrapes, MQTT sessions and snapshots interact? | [Architecture](docs/development/architecture.md) |
| Which device messages and fields can we trust? | [Protocol and model identification](docs/development/protocol.md) |
| Which source files and tests cover a behavior? | [Source map](docs/development/source-map.md) |
| How do I reproduce a test? | [Testing](docs/development/testing.md) |
| What has been verified on hardware? | [Validation records](docs/development/validation.md) |
| What remains open? | [Roadmap](docs/development/roadmap.md) |

## Run both offline suites

Use Python 3.12 to match the container. From the repository root, install both sets of dependencies into a local virtual environment. Both `discover -s tests` and the older `discover -s .` find the exporter tests. Run the Mac suite separately.

```sh
python3 -m venv .agents/work/dev
.agents/work/dev/bin/python -m pip install -r requirements.txt -r probe/ecoflow-wifi-cloud-probe/requirements.txt
.agents/work/dev/bin/python -B -m unittest discover -s tests -p 'test_*.py' -q
.agents/work/dev/bin/python -B -m unittest discover -s probe/ecoflow-wifi-cloud-probe -p 'test_*.py' -q
```

Use synthetic reports and mocks. The offline suites need no app login, external broker or Keychain access. Install OpenSSL to exercise certificate tests. Reserve [live testing](docs/development/testing.md#真實設備端到端測試) for an explicitly planned hardware check. It connects to the cloud with real credentials.

## Test a local build

Use a separate test checkout or a free local port. The supplied [Compose file](compose.yaml) normally uses a published image. Point it at your local build for the test. These commands start an isolated Compose project on loopback without any device credentials.

```sh
docker build -t ecoflow-exporter:local .
(
  export EXPORTER_IMAGE=ecoflow-exporter:local EXPORTER_BIND_IP=127.0.0.1
  export EXPORTER_TLS_ENABLED=false EXPORTER_PORT=19098
  docker compose -p ecoflow-dev config --quiet
  docker compose -p ecoflow-dev up -d --wait
  curl -fsS --noproxy '*' http://127.0.0.1:19098/healthz
  curl -fsS --noproxy '*' http://127.0.0.1:19098/metrics
)
```

Look for `ok` and `ecoflow_exporter_build_info`. For an untouched checkout, add `--build-arg VCS_REF="$(git rev-parse HEAD)"` to the build command to record the commit. Leave the revision as `unknown` for uncommitted changes. To stop the test project, run `docker compose -p ecoflow-dev down` from the same directory.

## Review a change

- **Device access.** Keep reads limited to the configured device. Preserve the fixed property GET, subscription check and cooldown. Never add control writes or arbitrary MQTT topics.
- **Readings.** Test a missing field, a valid zero, stale data and disconnection. Cached messages and replies must not refresh live values. AC transitions require continuous observations of the native flag.
- **Compatibility.** For changes to units, labels, query parameters or availability, check the [scrape example](vmagent.yml), [dashboard](examples/GRAFANA.md), [alert rules](examples/ALERTS.md), tests and [migration guide](docs/migration.md). Keep the English, Simplified Chinese and Traditional Chinese user guides synchronized.
- **Packaging.** Keep the runtime files in the [Dockerfile](Dockerfile) and [.dockerignore](.dockerignore) allowlists in sync. Preserve [third-party notices](NOTICE) and [schema licensing](vendor/LICENSE). Regenerate generated Protobuf code from the schema when necessary.
- **Privacy.** Keep scratch files, local results and virtual environments under the ignored `.agents/` directory. Never commit real account details, serial numbers, tokens, private keys, raw cloud messages or scrape URLs with parameters.

## Before publishing

The [container workflow](.github/workflows/publish-container.yml) runs on repository-scoped Debian 13 x64 runners with Docker and the `ecoflow-exporter` label. Only owner pushes to `main` and `v*` tags trigger it. Run the checks above locally before proposing changes. Keep untrusted pull request code off these persistent machines.

The workflow checks for secrets, runs both Python suites, tests the rules, validates Compose and smoke-tests a local image. It publishes to GHCR after checks on Linux amd64 and arm64. Only `main` updates `latest`.

For a release, align the version in [ecoflow_exporter/build_info.py](ecoflow_exporter/build_info.py), the [changelog](CHANGELOG.md), pinned user examples and dashboard links. Verify the published image digest, both platforms and the exported version. Record offline, container and hardware evidence separately in the [validation records](docs/development/validation.md).
