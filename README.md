# Local AI Gateway and Governance Lab

A learning project using **LiteLLM, Docker Compose, PostgreSQL, and Python** to
explore model access, rate limits, budgets, load balancing, and fallback.

**No OpenAI or Anthropic API account is required for this configuration.**
Successful model responses are fixed mocks. The failure demo connects to an
intentionally unavailable local endpoint and then falls back to a mock.
This is not an autonomous agent, production banking platform, or real-provider
performance benchmark. Use synthetic questions only.

## Architecture

```text
Python application -- virtual key --> LiteLLM gateway (localhost:4000)
                                         |
                                         +--> PostgreSQL: teams, keys, spend
                                         |
                                         +--> banking-demo
                                         |      +-- mock deployment A
                                         |      +-- mock deployment B
                                         |
                                         +--> risk-demo: risk-team mock
                                         |
                                         +--> failover-demo: unavailable local backend
                                                |
                                                +-- fallback --> banking-demo
```

Docker runs one gateway container and one database container. The mock
deployments are configuration entries, not additional containers. PostgreSQL is
not published on a host port; the gateway connects to `db:5432` over the Compose
network. Inside a container, `localhost` means that container, not your Mac.

## What each file does

| File | Purpose |
| --- | --- |
| `compose.yaml` | Starts the gateway and PostgreSQL with persistent database storage. |
| `litellm_config.yaml` | Defines model aliases, deployment IDs, mock responses, routing, and fallback. |
| `.env.example` | Blank setting names to share publicly. |
| `.env` | Your private local credentials; never publish this file. |
| `requirements.txt` | Pinned Python client dependencies, separate from container dependencies. |
| `gateway_setup.json` | Desired team/key policies, with no actual key values. |
| `provision_gateway.py` | Preview, read-only policy checking, and optional teams-only creation. |
| `test_provision_gateway.py` | Offline unit tests for teams-only provisioning. |
| `*_client.py`, `client.py` | Small application examples using virtual keys. |
| `rate_limit_test.py` | Three-request rate-limit exercise with SDK retries disabled. |

The JSON manifest does **not** configure LiteLLM automatically. Dashboard
changes live in PostgreSQL. Follow the manual setup below to recreate them.
Automatic virtual-key creation is deliberately not implemented.

## Prerequisites

- Docker Desktop installed and running, including Docker Compose.
- Python 3.11 (the version used to build this lab).
- An editor for YAML, JSON, Python, and local environment files.
- Port `4000` free on your machine.

Commands below use macOS/Linux shell syntax. Run them from the downloaded or
cloned project directory. No separate host PostgreSQL installation is needed.
Docker Desktop is free for personal learning under its applicable terms; check
its licensing before using it professionally.

Check the tools:

```sh
docker --version
docker compose version
python3 --version
docker info
```

If Docker was installed into your user's directory but is not found on macOS:

```sh
export PATH="$HOME/.docker/bin:$PATH"
```

Add that line once to `~/.zshrc` if you want it in future interactive zsh
sessions. PATH makes the command discoverable; Docker Desktop must still run.

## 1. Create the Python environment

For a new checkout:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pip check
```

Activate `.venv` again in each new terminal before running the Python scripts.
Installing the `openai` package does not mean requests must go to OpenAI:
these clients direct it to the local LiteLLM URL.

## 2. Create your own infrastructure credentials

**New installations only.** The following command creates `.env` from the
example and generates three independent local secrets. It refuses to overwrite
an existing `.env` and does not print secret values.

```sh
python - <<'PY'
import os
import secrets
from pathlib import Path

template = Path(".env.example").read_text()
for name in ("POSTGRES_PASSWORD", "LITELLM_MASTER_KEY", "LITELLM_SALT_KEY"):
    prefix = "" if name == "POSTGRES_PASSWORD" else "sk-"
    template = template.replace(
        f"{name}=\n", f"{name}={prefix}{secrets.token_hex(32)}\n"
    )

fd = os.open(".env", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
with os.fdopen(fd, "w") as file:
    file.write(template)
print("Created private .env; secret values are hidden.")
PY
```

What these values mean:

- `POSTGRES_PASSWORD`: Password for LiteLLM's database connection.
- `LITELLM_MASTER_KEY`: Local gateway administrator credential, not a provider key.
- `LITELLM_SALT_KEY`: Used to encrypt credentials stored by LiteLLM. Keep it stable.
- The four application-key entries remain blank until you create keys below.

`.env` is plain text, not an encrypted vault. Its mode `600` restricts access to
your user. Git exclusions prevent accidental tracking of new files, but cannot
remove secrets already committed to history.

Do not regenerate database credentials over an existing database volume:
PostgreSQL initialization settings do not reset an existing database password.
Changing the salt can make previously stored credentials unreadable.

## 3. Start LiteLLM and PostgreSQL

```sh
docker compose config --quiet
docker compose up -d
docker compose ps -a
```

Use `--quiet` when validating Compose: ordinary `docker compose config` can
display interpolated passwords.

Expect PostgreSQL to become `healthy` and LiteLLM to remain `Up`. First startup
can take a few minutes while images download and database tables initialize.
`Up` alone does not prove the application is ready.

Check the application:

```sh
curl --fail --silent --show-error http://127.0.0.1:4000/health/liveliness
curl --fail --silent --show-error http://127.0.0.1:4000/health/readiness
```

Open [http://127.0.0.1:4000/ui/](http://127.0.0.1:4000/ui/).
For this local bootstrap configuration:

- Username: `admin`
- Password: Your `.env` value of `LITELLM_MASTER_KEY`.

Use your local editor to copy the password privately. Never paste it into an
issue, screenshot, terminal output, or chat.

The gateway is bound to `127.0.0.1`, not exposed to your network. This bootstrap
admin login is for local learning, not production authentication.

## 4. Create teams manually in the dashboard

Open **Teams**, then **Create Team** or its equivalent. UI labels can differ
between LiteLLM versions. Create the following teams:

| Team | Allowed model aliases | Max Budget (USD) | RPM | Budget duration |
| --- | --- | --- | --- | --- |
| Customer Support | `banking-demo`, `failover-demo` | `0.02` | `4` | Unset |
| Risk Analysis | `risk-demo` | `0.02` | `4` | Unset |

Leave other optional fields at their defaults. No additional human members are
needed for the application-key exercises. If your UI requires an owner/member,
use your local administrator account and note that difference in your setup.

Unset duration means these exercise budgets do not automatically renew.
Team RPM and budgets are shared by keys belonging to that team.

The alias `failover-demo` belongs only to the Customer Support exercise. It is
not permission to access the Risk Analysis model.

## 5. Create your own virtual keys manually

Open **Virtual Keys**, then **Create New Key**. Use the exact aliases and
settings below so the optional configuration checker can recognize them.

Choose **LLM API/application** key type if offered. Do not create a management
key or assign proxy-administrator privileges to an application. Key ownership
and role inheritance are separate from model allowlists; a model restriction
alone is not proof that a key lacks administrator access.

| Key alias | Team | Allowed models | Key RPM | Key Max Budget | Local environment name |
| --- | --- | --- | --- | --- | --- |
| `banking-demo-app` | None | `banking-demo` | `2` | `0.01` | `LITELLM_VIRTUAL_KEY` |
| `customer-support-app` | Customer Support | `banking-demo`, `failover-demo` | `2` | Unset | `CUSTOMER_SUPPORT_API_KEY` |
| `customer-support-reporting` | Customer Support | `banking-demo` | Unset | Unset | `CUSTOMER_SUPPORT_REPORTING_KEY` |
| `risk-analysis-app` | Risk Analysis | `risk-demo` | Unset | Unset | `RISK_ANALYSIS_API_KEY` |

Leave key expiration and budget duration unset for the lab. A team key with no
individual limit is still subject to its team's applicable limits.

For each key:

1. Select the correct team explicitly; a similar name does not associate it.
2. Copy the **full generated key** privately when it appears.
3. Open `.env` in your editor.
4. Paste it after `=` on the corresponding existing line.
5. Preserve all other lines and save. Avoid duplicate entries.

A masked preview such as `sk-...abcd`, a key hash, the alias, and the team ID are
not usable secret key values. If the full key is lost, follow a deliberate
recovery/revocation process in your own lab; do not copy another person's key.

Do not put real secrets in `gateway_setup.json`, `.env.example`, or Python
source. You do not need to restart Docker after saving a virtual key for a
new Python process: the Python script reads `.env` when it starts.

## 6. Run the clients and verify the policies

Run each command separately. Avoid simultaneous requests while learning the
limits; wait 65 seconds before retesting if you receive HTTP 429.

| Command | Key used | Expected result |
| --- | --- | --- |
| `python client.py` | `banking-demo-app` | Banking deployment A or B mock text. |
| `python team_client.py` | `customer-support-app` | Banking deployment A or B mock text. |
| `python reporting_client.py` | `customer-support-reporting` | Banking deployment A or B mock text. |
| `python risk_client.py` | `risk-analysis-app` | Risk-team mock text. |
| `python failover_client.py` | `customer-support-app` | Banking A or B text after the primary backend fails. |

The clients use `http://127.0.0.1:4000/v1`; run them on the same host as the
gateway. Two scripts share the Customer Support application key, so they share
its key-level request allowance as well as the team's allowance.

Then compare saved policy fields with the manifest:

```sh
python provision_gateway.py
python provision_gateway.py --check
```

The first command previews local settings. The second uses the local master
key for read-only management lookups; expect four key PASS results and two
team PASS results. It does not create resources, reset budgets, send inference
requests, or test every possible privilege or expiry condition.

`FAIL` identifies configuration drift. Inspect the named field instead of
assuming the checker will correct it. Exit status is nonzero on a failed check.

### Optional: teams-only setup assistance

Instead of manually creating teams, an administrator can use:

```sh
python provision_gateway.py --apply-teams
```

It creates missing teams, reuses matching teams, and refuses conflicting
settings or ambiguous aliases. It never creates application keys or writes
`.env`. Run it twice on matching teams and expect `Created 0 teams; reused 2 teams`.
Creation is not a multi-team transaction; if a later API call fails, earlier
creations may remain. Inspect and rerun safely rather than deleting resources.

There is no `--apply-keys` mode.

## 7. Guided experiments

These are local demonstrations, not production guarantees. Restore every
temporary configuration change when finished.

### Model access and cross-team rejection

- Change only `team_client.py`'s requested model to `risk-demo`. Keep its
  Customer Support key. Expect HTTP 403.
- Restore `banking-demo`.
- Change only `risk_client.py`'s requested model to `banking-demo`. Keep its
  Risk Analysis key. Expect HTTP 403.
- Restore `risk-demo` and confirm normal requests succeed again.

Both models must work with their authorized keys first. An invalid/nonexistent
model name is not a conclusive access-control test. Since both key and team
allowlists restrict the models, this exercise does not identify which layer
rejected the request.

### Request-rate limits and recovery

Avoid other use of `banking-demo-app` for at least 65 seconds, then run:

```sh
python rate_limit_test.py
```

With the key's 2-RPM setting, normally expect two successes and then a 429.
Window boundaries or previous requests can affect the result. SDK retries are
disabled in this test. Wait at least 65 seconds and verify `python client.py`
succeeds again. Do not confuse 429 with a model-access failure.

### Individual and shared team budgets

The dashboard may calculate and record nonzero mock costs. These are **not
provider charges**, and they do not validate real provider billing accuracy.

1. Make a successful request and inspect the corresponding key/team's Spend.
2. For the individual test, edit `banking-demo-app`'s Max Budget to a small
   positive amount below its already-recorded spend.
3. After waiting out the rate limit, run `python client.py`. Expect an explicit
   budget-exceeded message (HTTP 422 in the tested setup).
4. Restore its key budget to `0.01` and confirm recovery.
5. For the shared-team test, change **Customer Support's team** Max Budget
   below its already-recorded spend; do not add budgets to its individual keys.
6. Run `team_client.py` and `reporting_client.py`. Both should be blocked by the
   same team budget. The error should identify `Team`, not just an individual key.
7. Restore the team budget to `0.02`, wait out rate limits, and verify recovery.

Do not use a zero budget to infer behavior; choose a positive value below the
actual recorded amount. Existing spend counts when changing a limit. Dashboard
rounding can hide small amounts. This tests enforcement against existing
accounting, not gradual exhaustion by paid calls.

Token/cost accounting and in-flight requests mean gateway budgets should not
be treated as exact billing guarantees. Real deployments also need appropriate
provider-side controls.

### Load balancing

`banking-demo` has two distinct deployment IDs. `simple-shuffle` selects an
eligible deployment randomly, not in alternating order.

After 65 idle seconds, run `python team_client.py` about six times, spacing
requests at least 35 seconds apart and avoiding other team traffic. Record A/B
responses. A small sample need not be evenly split or include both backends.
Check the loaded models if repeated samples never show one deployment.

This verifies simulated routing, not increased provider quota, latency, or
throughput. Copying an upstream API key into two entries does not create
independent upstream capacity.

### Failure and fallback

`failover-demo` points to `127.0.0.1:9999` **inside the gateway container**, where
this Compose setup runs no model server. It has a short backend timeout.
The configured fallback sends failures to the `banking-demo` group.

```sh
python failover_client.py
```

The client still requests `failover-demo`; A/B mock text is returned by the
fallback. In dashboard request history, inspect timestamps, outcomes, and
deployment IDs. The failing ID is `deliberately-unavailable-backend`; successful
IDs are `banking-deployment-a` or `banking-deployment-b`.

For a controlled before/after test, back up the config, temporarily remove only
the `fallbacks` mapping under `router_settings`, restart LiteLLM, and request
`failover-demo`. Expect a connection-related failure with no fallback attempted.
Restore the mapping, restart, and repeat the unchanged client request.
Do not change the client's model to `banking-demo` to claim fallback succeeded.

This simulates local backend failure, not a real provider outage. Do not expose
or rely on the intentionally broken endpoint for production work.

## 8. Offline tests and configuration validation

These tests use synthetic credentials and mocked API calls, not your live keys:

```sh
python -m unittest discover -s . -p 'test_*.py' -v
python -m compileall -q -x '/\.venv/' .
python -m json.tool gateway_setup.json > /dev/null
docker compose config --quiet
```

Unit tests cover matching-team reuse, simulated creation and repeatability,
conflict and duplicate refusal, invalid settings, and safe HTTP error messages.
They do not replace fresh-database integration tests or prove every browser
workflow.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| `docker: command not found` | Check Docker installation and shell PATH. |
| Cannot connect to Docker daemon | Start Docker Desktop and wait for its engine. |
| Safari/browser cannot connect | Check `docker compose ps -a`; the gateway may have exited. Use `http://`, not `https://`. |
| YAML error / container `Exited (1)` | Check spaces, trailing tabs, indentation, and accidentally concatenated lines in `litellm_config.yaml`. |
| Required variable missing | Check `.env` is in the project directory and the named value is non-empty. |
| `KeyError` in a client | Check the expected application-key environment name in `.env` and activate `.venv`. |
| HTTP 401 | Check the full key, not its masked preview; confirm it is valid for this gateway. |
| HTTP 403 | Check both key and team model allowlists and the requested alias. |
| HTTP 429 | Pause other requests using the same key/team, wait 65 seconds, then retry. |
| Budget error | Inspect the error's Key/Team and recorded spend; restore the intended limit. |
| Slow request | Check backend errors/retries; `team_client.py` and `failover_client.py` set SDK timeout and disable SDK retries. |
| `--check` fails after an experiment | Restore model allowlists, RPM and budgets to `gateway_setup.json`. |

For local diagnosis:

```sh
docker compose ps -a
docker compose logs --tail 80 litellm
```

Logs may contain sensitive configuration, identifiers, URLs, or prompt data.
Inspect privately and redact them before sharing. Do not enable debug/full
prompt logging casually. A Python `KeyboardInterrupt` after Control+C is normal;
it stops the waiting script, not the Docker services.

Configuration-file edits require `docker compose restart litellm`. Changes to
Compose environment or service definitions require `docker compose up -d` to
recreate affected containers. Dashboard policies and fresh Python reads of
application-key values normally do not need a gateway restart.

An exported shell variable can take precedence over `.env` because the example
clients use `load_dotenv()` without overriding the existing environment. Clear
only the conflicting variable or use a clean shell; do not print its value.

## Stop and resume without losing the database

```sh
docker compose stop
docker compose start
```

Alternatively, `docker compose down` removes the project's containers/network,
but retains the named database volume; `docker compose up -d` recreates them.
Keep the same project directory/project name to reuse the same Compose volume.

**Do not use `down -v`, volume deletion, or system-wide prune commands if you
want to keep your teams, keys, and spend.** Keep infrastructure credentials
consistent with the existing volume. Back up data and secrets deliberately
before making destructive changes.

## Before publishing

- Share source/configuration, `requirements.txt`, and blank `.env.example`.
- Never share `.env`, real keys, database exports/volumes, `.venv`, or raw logs.
- Confirm `.gitignore` excludes secrets before staging; avoid blindly adding
  all files, and inspect the staged diff and history before pushing.
- If a secret was committed, ignoring the file later is insufficient: revoke
  or rotate the exposed credential and address the repository history.
- Readers generate their **own** infrastructure and application credentials.
- This repository has no built-in provider API credentials and needs none for
  its current mocks. Do not add real provider keys just to run the demos.

An accurate project description is:

> Built a local LiteLLM gateway using Docker Compose and PostgreSQL; validated
> model access, request-rate limits, individual/shared budgets, mock deployment
> routing, and failure/fallback behavior using Python clients.

Do not claim real-provider failover, production banking security, exact billing
caps, or measured throughput improvements from these mock exercises.

## References and attribution

- Tutorial inspiration: [Every AI Engineer Must Know This | AI Gateway – Practical demo](https://www.youtube.com/watch?v=OSPcbm727YM),
  Applied with AI – Sanjay Kumar.
- [LiteLLM repository](https://github.com/BerriAI/litellm) and
  [Docker quickstart](https://docs.litellm.ai/docs/proxy/docker_quick_start).
- [LiteLLM virtual keys](https://docs.litellm.ai/docs/proxy/virtual_keys),
  [load balancing](https://docs.litellm.ai/docs/proxy/load_balancing), and
  [fallbacks](https://docs.litellm.ai/docs/proxy/reliability).
- [Docker Desktop installation](https://docs.docker.com/desktop/setup/install/mac-install/).
- [PostgreSQL container image](https://hub.docker.com/_/postgres).

This lab follows the tutorial's described capabilities; it is not a claim to
reproduce unseen source code verbatim. Respect the upstream projects' licenses.
