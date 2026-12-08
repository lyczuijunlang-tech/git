import json
import tempfile
import unittest
from unittest.mock import patch

from langchain_core.documents import Document

from directions import workspaces
from discovery import DiscoveryError
from planning import plan


class PlanningTests(unittest.TestCase):
    def test_model_privacy_and_evidence_changes(self):
        doi = "10.1234/example"
        paper = {"doi":doi,"title":"Illustrative RIS","year":2025}
        text = "PRIVATE LOCAL EXCERPT. Our measurement campaign collected complex CSI at transmitter positions. https://zenodo.org/records/18714621"
        doc = Document(page_content=text, metadata={"id":"source-1","doi":doi,"title":"Illustrative RIS","page":2,
                                                    "url":"/api/example#page=2"})
        requests = []

        def model(base, route, key, body):
            requests.append(body)
            obj = ({"suggestions":["可先整理数据字典。"]} if "ready_data_count" in body["messages"][1]["content"]
                   else {"goal":"研究宽带 CSI","queries":["RIS measured CSI"],"steps":["检索论文","核对实测"]})
            return {"choices":[{"message":{"content":json.dumps(obj)}}]}

        with tempfile.TemporaryDirectory() as folder, patch.dict("os.environ",{"INDEX_DIR":folder}), \
             patch("planning.request_json",side_effect=model), \
             patch("planning.search_works",return_value={"papers":[paper],"queries":["RIS measured CSI"],"partial":False}), \
             patch("planning.direction_documents",return_value=[doc]), \
             patch("discovery.zenodo_file_sample",return_value={"name":"csi.mat","url":"https://zenodo.org/example"}):
            w = workspaces({"action":"create","idea":"RIS 宽带信道，我没有硬件，只能使用公开实测数据"})
            data = {"id":w["id"],"revision":w["revision"],"note":"先核对资料","base":"https://api.example.com",
                    "model":"test","key":"test-only-credential"}
            first = plan(data)
            self.assertEqual(first["report"]["model_calls"],["初步计划","证据后计划建议"])
            self.assertIn("已验证",first["report"]["plan"]["steps"][1])
            self.assertTrue(any(row["tool"] == "围绕缺项补检正文" for row in first["report"]["trace"]))
            self.assertNotIn("PRIVATE",json.dumps(requests))
            self.assertNotIn("test-only-credential",json.dumps(first))
            second = plan({**data,"revision":first["revision"],"note":"只看近三年，本周完成","share":True})
            self.assertIn("PRIVATE",json.dumps(requests[-1]))
            self.assertEqual(first["constraints"],second["constraints"])
            self.assertEqual(len(second["history"]),2)

    def test_partial_failures_leave_an_auditable_plan(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict("os.environ",{"INDEX_DIR":folder}), \
             patch("planning.request_json",side_effect=DiscoveryError("模拟模型失败")), \
             patch("planning.search_works",side_effect=DiscoveryError("模拟 Crossref 失败")):
            w = workspaces({"action":"create","idea":"RIS"})
            w = plan({"id":w["id"],"revision":w["revision"],"note":"仅使用公开数据",
                      "base":"https://api.example.com","model":"test","key":"test-only-credential"})
            self.assertEqual(len(w["report"]["issues"]),3)
            self.assertTrue(w["report"]["search"]["unavailable"])
            self.assertTrue(w["report"]["plan"]["steps"])
            self.assertEqual(w["report"]["model_calls"],[])
