import base64
import json
import os
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import directions
import discovery


class WorkspaceTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        env = patch.dict(os.environ, INDEX_DIR=folder.name)
        env.start()
        self.addCleanup(env.stop)
        self.a, self.b = [directions.workspaces({"action":"create","idea": idea})
                          for idea in ("ISAC resource allocation", "RIS near-field localization")]
        self.config = {"base":"https://provider.example/v1","key":"unit-test-only","model":"flash"}

    def upload(self, workspace, text):
        return directions.workspaces({"action":"upload","id":workspace["id"], "name":"study.md",
                                      "content":base64.b64encode(text.encode()).decode()})

    def test_direction_scope_followups_and_network_boundary(self):
        a = self.upload(self.a,"ISAC allocation: local lab note")
        self.assertEqual(self.upload(a,"ISAC allocation: local lab note")["revision"], a["revision"])
        self.upload(self.b,"RIS unrelated note")
        def model(base, route, key, payload):
            self.assertEqual((base,route,key),(self.config["base"],"/chat/completions",self.config["key"]))
            ctx = json.loads(payload["messages"][1]["content"])
            self.assertNotIn("unrelated",str(ctx))
            if ctx["previous_plan"]:
                self.assertEqual(ctx["recent_requests"],["first request"])
                self.assertIn("local lab note",str(ctx["reference_excerpts"]))
            else:
                self.assertNotIn("reference_excerpts",ctx)
            plan = {"goal":ctx["new_request"],"steps":["survey","validate"],"criteria":["measured"],
                    "years":[2023,2026],"queries":["ISAC measured","ISAC experimental"]}
            return {"choices":[{"message":{"content":json.dumps(plan)}}]}
        def crossref(base, route):
            self.assertEqual(base,"https://api.crossref.org")
            args = parse_qs(urlsplit(route).query)
            self.assertIn("from-pub-date:2023-01-01",args["filter"][0])
            return {"message":{"items":[{"DOI":"10.123/demo","title":["example"]}]}}
        with patch.object(directions,"request_json",side_effect=model), patch.object(discovery,"request_json",side_effect=crossref):
            for i,note in enumerate(["first request","measured evidence only"]):
                a = directions.plan({**self.config,"id":a["id"],"revision":a["revision"],"note":note,"share":bool(i)})
                self.assertEqual(len(a["report"]["search"]["papers"]),1)
        saved = directions.workspaces({"action":"get","id":a["id"]})
        self.assertEqual(saved["report"]["plan"]["goal"],"measured evidence only")
        self.assertNotIn(self.config["key"],str(saved))
        self.assertIsNone(directions.workspaces({"action":"get","id":self.b["id"]})["report"])
        with self.assertRaises(discovery.DiscoveryError):
            directions.plan({**self.config,"id":a["id"],"revision":0})

    def test_search_failure_keeps_plan(self):
        plan = {"goal":"x","steps":["one","two"],"criteria":["A"],"queries":["ISAC"]}
        with patch.object(directions,"request_json",return_value={"choices":[{"message":{"content":json.dumps(plan)}}]}), patch.object(discovery,"request_json",side_effect=discovery.DiscoveryError("offline")):
            out = directions.plan({**self.config,"id":self.a["id"],"revision":0})
        self.assertTrue(out["report"]["search"]["unavailable"])
        self.assertEqual(out["report"]["plan"]["goal"],"x")

    def test_private_address_rejected(self):
        with self.assertRaises(discovery.DiscoveryError):
            discovery.request_json("https://127.0.0.1", "/models", self.config["key"])


if __name__ == "__main__":
    unittest.main()

