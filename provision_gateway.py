import argparse
import json
import math
import os
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import NAMESPACE_URL, uuid5

from dotenv import dotenv_values

PROJECT_DIR = Path(__file__).resolve().parent
BASE_URL = "http://127.0.0.1:4000"
TEAM_FIELDS = ("models", "max_budget", "budget_duration", "rpm_limit")


class GatewayCheckError(Exception):
    """A diagnostic that never includes request URLs or credential values."""


def send_management_request(request):
    try:
        with urlopen(request, timeout=15) as response:
            return json.load(response)
    except HTTPError as error:
        raise GatewayCheckError(
            f"Management API returned HTTP {error.code}; credentials hidden."
        ) from None
    except (URLError, TimeoutError):
        raise GatewayCheckError(
            "Cannot reach the local gateway within the timeout."
        ) from None
    except (ValueError, OSError):
        raise GatewayCheckError("Could not read a valid gateway API response.") from None


def management_get(route, parameters=None):
    query = "?" + urlencode(parameters) if parameters else ""
    request = Request(
        BASE_URL + route + query,
        headers={"Authorization": "Bearer " + os.environ["LITELLM_MASTER_KEY"]},
        method="GET",
    )
    return send_management_request(request)


def create_team(payload):
    request = Request(
        BASE_URL + "/team/new",
        data=json.dumps(payload).encode(),
        headers={
            "Authorization": "Bearer " + os.environ["LITELLM_MASTER_KEY"],
            "Content-Type": "application/json",
        },
        method="POST",
    )
    # Do not retry a creation request automatically after an ambiguous timeout.
    return send_management_request(request)


def load_master_key(local_settings):
    master_key = local_settings.get("LITELLM_MASTER_KEY")
    if not master_key:
        raise GatewayCheckError("LITELLM_MASTER_KEY is missing or empty in .env.")
    os.environ["LITELLM_MASTER_KEY"] = master_key


def differences(actual, expected, fields):
    mismatches = []
    for field in fields:
        saved = actual.get(field)
        desired = expected.get(field)
        if field == "models" and isinstance(saved, list) and isinstance(desired, list):
            matches = set(saved) == set(desired)
        else:
            matches = saved == desired
        if not matches:
            mismatches.append(field)
    return mismatches


def validate_team_settings(teams):
    if not isinstance(teams, list):
        raise GatewayCheckError("The teams configuration must be a list.")
    aliases = set()
    for team in teams:
        if not isinstance(team, dict) or not all(
            name in team for name in ("alias", *TEAM_FIELDS)
        ):
            raise GatewayCheckError("A team configuration is missing required fields.")
        alias = team["alias"]
        if not isinstance(alias, str) or not alias.strip() or alias in aliases:
            raise GatewayCheckError("Team aliases must be non-empty and unique.")
        aliases.add(alias)
        models = team["models"]
        if not isinstance(models, list) or not models or not all(
            isinstance(model, str) and model.strip() for model in models
        ):
            raise GatewayCheckError("Each team needs an explicit, non-empty model list.")
        budget = team["max_budget"]
        if budget is not None and (
            type(budget) not in (int, float)
            or not math.isfinite(budget)
            or budget < 0
        ):
            raise GatewayCheckError("Team budgets must be finite, non-negative numbers.")
        rpm = team["rpm_limit"]
        if rpm is not None and (type(rpm) is not int or rpm < 0):
            raise GatewayCheckError("Team RPM limits must be non-negative integers.")
        duration = team["budget_duration"]
        if duration is not None and (
            not isinstance(duration, str) or not duration.strip()
        ):
            raise GatewayCheckError("Budget duration must be null or a non-empty string.")


def apply_teams(setup, local_settings):
    """Create missing teams only; refuse drift instead of updating existing teams."""
    desired = setup["teams"]
    validate_team_settings(desired)
    load_master_key(local_settings)
    existing = management_get("/team/list")
    if not isinstance(existing, list) or not all(
        isinstance(team, dict) and team.get("team_id") for team in existing
    ):
        raise GatewayCheckError("Unexpected team-list response; no teams were created.")

    # Check every existing match before sending any creation requests.
    missing = []
    reused = []
    for expected in desired:
        matches = [
            team for team in existing
            if team.get("team_alias") == expected["alias"]
        ]
        if len(matches) > 1:
            raise GatewayCheckError("Duplicate live team aliases found; resolve manually.")
        if matches:
            mismatches = differences(matches[0], expected, TEAM_FIELDS)
            if matches[0].get("blocked"):
                mismatches.append("blocked")
            if mismatches:
                raise GatewayCheckError(
                    f"{expected['alias']}: conflicting {', '.join(mismatches)}. "
                    "No teams were created or updated."
                )
            reused.append(expected["alias"])
        else:
            # Stable IDs guard against duplicates on sequential reruns.
            team_id = str(uuid5(
                NAMESPACE_URL, f"{BASE_URL}/ai-gateway-lab/teams/{expected['alias']}"
            ))
            if any(team["team_id"] == team_id for team in existing):
                raise GatewayCheckError("Generated team ID is already in use; stopped.")
            missing.append((expected, team_id))

    print("APPLY TEAMS: only missing teams may be created.")
    for alias in reused:
        print(f"REUSED: {alias}; existing settings unchanged.")
    for expected, team_id in missing:
        payload = {name: expected[name] for name in TEAM_FIELDS}
        payload.update(team_alias=expected["alias"], team_id=team_id)
        create_team(payload)
        actual = management_get("/team/info", {"team_id": team_id}).get("team_info")
        if (
            not isinstance(actual, dict)
            or actual.get("team_id") != team_id
            or actual.get("team_alias") != expected["alias"]
            or differences(actual, expected, TEAM_FIELDS)
        ):
            raise GatewayCheckError(
                "A created team did not verify. Stop and inspect it before continuing."
            )
        print(f"CREATED: {expected['alias']}; saved policies verified.")

    print(f"\nCreated {len(missing)} teams; reused {len(reused)} teams.")
    print("No existing teams or keys modified. No keys created. No .env writes.")
    return 0


def preview(setup, local_settings):
    print("PREVIEW ONLY: no gateway settings or files will be changed.")
    print("\nTeams described in the configuration:")
    for team in setup["teams"]:
        models = ", ".join(team["models"])
        print(
            f"- {team['alias']}: models={models}, "
            f"budget=${team['max_budget']}, RPM={team['rpm_limit']}"
        )

    print("\nKeys described in the configuration:")
    for key in setup["keys"]:
        variable_name = key["env_var"]
        has_local_value = bool(local_settings.get(variable_name))
        status = "local value present" if has_local_value else "local value missing"
        team_name = key["team"] or "No team"
        print(f"- {key['alias']}: team={team_name}")
        print(f"  {variable_name}: {status}")

    print("\nLocal values have not yet been verified against LiteLLM.")
    print("No secret values were displayed.")


def check_gateway(setup, local_settings):
    print("READ-ONLY CHECK: no gateway settings or files will be changed.")
    load_master_key(local_settings)
    teams = {}
    failures = 0

    for key in setup["keys"]:
        value = local_settings.get(key["env_var"])
        if not value:
            print(f"FAIL: {key['alias']}: local credential is missing.")
            failures += 1
            continue
        try:
            payload = management_get("/key/info", {"key": value})
            info = payload.get("info")
            if not isinstance(info, dict):
                raise GatewayCheckError("API response has no valid key record.")
            mismatches = differences(info, key, ("models", "rpm_limit", "max_budget"))
            if info.get("key_alias") != key["alias"]:
                mismatches.append("alias")
            if info.get("blocked"):
                mismatches.append("blocked")

            team_alias = None
            team_id = info.get("team_id")
            if team_id:
                if team_id not in teams:
                    payload = management_get("/team/info", {"team_id": team_id})
                    team = payload.get("team_info")
                    if not isinstance(team, dict):
                        raise GatewayCheckError("API response has no valid team record.")
                    teams[team_id] = team
                team_alias = teams[team_id].get("team_alias")
            if team_alias != key["team"]:
                mismatches.append("team")
            if mismatches:
                print(f"FAIL: {key['alias']}: differs in {', '.join(mismatches)}.")
                failures += 1
            else:
                print(f"PASS: {key['alias']}: registered key and policies match.")
        except GatewayCheckError as error:
            print(f"FAIL: {key['alias']}: {error}")
            failures += 1

    for expected in setup["teams"]:
        matches = [
            team for team in teams.values()
            if team.get("team_alias") == expected["alias"]
        ]
        if len(matches) != 1:
            print(f"FAIL: {expected['alias']}: could not identify one linked team.")
            failures += 1
            continue
        actual = matches[0]
        fields = ("models", "max_budget", "budget_duration", "rpm_limit")
        mismatches = differences(actual, expected, fields)
        if mismatches:
            print(f"FAIL: {expected['alias']}: differs in {', '.join(mismatches)}.")
            failures += 1
        else:
            print(f"PASS: {expected['alias']}: team policies match.")

    print(f"\nChecked {len(setup['keys'])} key entries and {len(setup['teams'])} teams.")
    print("No resources created, updated, or deleted. No model requests sent.")
    return 1 if failures else 0


def main():
    parser = argparse.ArgumentParser(
        description="Preview, verify, or create missing gateway-lab teams."
    )
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument(
        "--check",
        action="store_true",
        help="Compare saved policies with LiteLLM using read-only APIs.",
    )
    modes.add_argument(
        "--apply-teams",
        action="store_true",
        help="Create missing teams only; refuse conflicts and preserve existing keys.",
    )
    args = parser.parse_args()
    try:
        with (PROJECT_DIR / "gateway_setup.json").open() as file:
            setup = json.load(file)
        local_settings = dotenv_values(PROJECT_DIR / ".env")
        if args.check:
            return check_gateway(setup, local_settings)
        if args.apply_teams:
            return apply_teams(setup, local_settings)
        preview(setup, local_settings)
        return 0
    except GatewayCheckError as error:
        print(f"ERROR: {error}")
        return 1
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        print(
            "ERROR: Could not read the expected configuration or API structure; "
            "values hidden."
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
