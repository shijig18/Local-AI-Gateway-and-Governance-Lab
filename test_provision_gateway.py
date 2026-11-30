import contextlib
import copy
import io
import json
import os
import unittest
from urllib.error import HTTPError
from unittest.mock import patch

import provision_gateway as gateway


class TeamProvisioningTests(unittest.TestCase):
    def setUp(self):
        self.team = {
            "alias": "Example Team",
            "models": ["banking-demo"],
            "max_budget": 0.02,
            "budget_duration": None,
            "rpm_limit": 4,
        }
        self.settings = {"LITELLM_MASTER_KEY": "synthetic-admin-value"}
        self.environment = patch.dict(os.environ)
        self.environment.start()
        self.addCleanup(self.environment.stop)

    def saved_team(self, expected=None, team_id="existing-team"):
        expected = expected or self.team
        return {
            "team_alias": expected["alias"],
            "team_id": team_id,
            **{name: expected[name] for name in gateway.TEAM_FIELDS},
        }

    def apply(self, teams=None):
        with contextlib.redirect_stdout(io.StringIO()):
            return gateway.apply_teams(
                {"teams": teams if teams is not None else [self.team]}, self.settings
            )

    def test_matching_team_is_reused(self):
        with patch.object(gateway, "management_get", return_value=[self.saved_team()]):
            with patch.object(gateway, "create_team") as create:
                self.assertEqual(self.apply(), 0)
        create.assert_not_called()

    def test_conflict_prevents_all_creation(self):
        conflicting = self.saved_team()
        conflicting["rpm_limit"] = 8
        missing = {**self.team, "alias": "Missing Team"}
        with patch.object(gateway, "management_get", return_value=[conflicting]):
            with patch.object(gateway, "create_team") as create:
                with self.assertRaises(gateway.GatewayCheckError):
                    self.apply([missing, self.team])
        create.assert_not_called()

    def test_duplicate_live_aliases_are_rejected(self):
        existing = [self.saved_team(), self.saved_team(team_id="second-team")]
        with patch.object(gateway, "management_get", return_value=existing):
            with patch.object(gateway, "create_team") as create:
                with self.assertRaises(gateway.GatewayCheckError):
                    self.apply()
        create.assert_not_called()

    def test_duplicate_manifest_aliases_are_rejected_before_network(self):
        with patch.object(gateway, "management_get") as get:
            with self.assertRaises(gateway.GatewayCheckError):
                self.apply([self.team, copy.deepcopy(self.team)])
        get.assert_not_called()

    def test_invalid_limits_and_empty_allowlists_are_rejected(self):
        invalid_values = (
            ("max_budget", -1), ("max_budget", float("nan")),
            ("max_budget", True), ("rpm_limit", -1),
            ("rpm_limit", 1.5), ("models", []),
        )
        for name, value in invalid_values:
            with self.subTest(name=name, value=value):
                invalid = {**self.team, name: value}
                with self.assertRaises(gateway.GatewayCheckError):
                    gateway.validate_team_settings([invalid])

    def test_creation_and_second_run_are_idempotent(self):
        saved = []

        def get(route, parameters=None):
            if route == "/team/list":
                return copy.deepcopy(saved)
            self.assertEqual(route, "/team/info")
            self.assertEqual(parameters["team_id"], saved[0]["team_id"])
            return {"team_info": copy.deepcopy(saved[0])}

        def create(payload):
            saved.append(copy.deepcopy(payload))

        with patch.object(gateway, "management_get", side_effect=get):
            with patch.object(gateway, "create_team", side_effect=create) as post:
                self.assertEqual(self.apply(), 0)
                self.assertEqual(self.apply(), 0)
        self.assertEqual(post.call_count, 1)
        self.assertEqual(saved[0]["team_alias"], self.team["alias"])
        self.assertNotIn("keys", saved[0])

    def test_wrong_saved_policy_after_creation_fails_verification(self):
        def get(route, parameters=None):
            if route == "/team/list":
                return []
            saved = self.saved_team(team_id=parameters["team_id"])
            saved["rpm_limit"] = 99
            return {"team_info": saved}

        with patch.object(gateway, "management_get", side_effect=get):
            with patch.object(gateway, "create_team"):
                with self.assertRaises(gateway.GatewayCheckError):
                    self.apply()

    def test_management_http_errors_hide_sensitive_details(self):
        marker = "synthetic-private-test-value"
        error = HTTPError(
            "http://localhost/key/info?key=" + marker, 403, marker, {}, None
        )
        with patch.dict(os.environ, {"LITELLM_MASTER_KEY": marker}):
            with patch.object(gateway, "urlopen", side_effect=error):
                with self.assertRaises(gateway.GatewayCheckError) as caught:
                    gateway.management_get("/key/info", {"key": marker})
        self.assertNotIn(marker, str(caught.exception))
        self.assertIn("403", str(caught.exception))

    def test_creation_uses_only_the_team_creation_endpoint(self):
        with patch.dict(os.environ, {"LITELLM_MASTER_KEY": "synthetic-admin-value"}):
            with patch.object(gateway, "urlopen", return_value=io.BytesIO(b"{}")) as send:
                gateway.create_team({"team_alias": "Example"})
        request = send.call_args.args[0]
        self.assertEqual(request.full_url, gateway.BASE_URL + "/team/new")
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(json.loads(request.data), {"team_alias": "Example"})

    def test_get_requests_have_no_body(self):
        with patch.dict(os.environ, {"LITELLM_MASTER_KEY": "synthetic-admin-value"}):
            with patch.object(gateway, "urlopen", return_value=io.BytesIO(b"[]")) as send:
                gateway.management_get("/team/list")
        request = send.call_args.args[0]
        self.assertEqual(request.get_method(), "GET")
        self.assertIsNone(request.data)


if __name__ == "__main__":
    unittest.main()
