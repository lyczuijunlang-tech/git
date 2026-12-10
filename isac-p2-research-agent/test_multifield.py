import json
import tempfile
import unittest
from unittest.mock import patch

from langchain_core.documents import Document

from directions import workspaces
from discovery import search_europe_pmc
from expert import review
from planning import discover


class MultiFieldTests(unittest.TestCase):
    def test_field_is_saved_per_direction(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict("os.environ",{"INDEX_DIR":folder}):
            a = workspaces({"action":"create","idea":"课堂反馈","field":"教育学"})
            b = workspaces({"action":"create","idea":"材料表征"})
            a = workspaces({"action":"set_field","id":a["id"],"field":"教育心理学"})
            self.assertEqual(a["field"],"教育心理学")
            self.assertEqual(workspaces({"action":"get","id":b["id"]})["field"],"跨学科")

    def test_europe_pmc_date_filter_and_open_access(self):
        record = {"source":"MED","id":"123","title":"Education and health","doi":"10.1234/ABC",
                  "isOpenAccess":"Y","pmcid":"PMC1234","pubYear":"2025"}
        with patch("discovery.request_json",return_value={"resultList":{"result":[record]}}) as client:
            result = search_europe_pmc(["health education"],[2024,2026],journal_only=True)["papers"][0]
            self.assertEqual(result["doi"],"10.1234/abc")
            self.assertEqual(result["oa_url"],"https://europepmc.org/articles/PMC1234")
            self.assertIn("FIRST_PDATE",client.call_args.args[1])
            self.assertIn("SRC%3AMED",client.call_args.args[1])

    def test_providers_merge_identical_doi(self):
        metadata = {"doi":"10.1234/test","title":"Example","url":"https://doi.org/10.1234/test","score":1}
        state = {"preliminary":{"queries":["education"]},"providers":["Crossref","Europe PMC"],
                 "years":[None,None],"journal_only":False,"issues":[],"trace":[]}
        with patch("planning.search_works",return_value={"papers":[metadata],"partial":False}), \
             patch("planning.search_europe_pmc",return_value={"papers":[{**metadata,"oa_url":"https://europepmc.org/articles/PMC1234"}],"partial":False}):
            result = discover(state)["search"]
        self.assertEqual(len(result["papers"]),1)
        self.assertEqual(result["papers"][0]["sources"],["Crossref","Europe PMC"])
        self.assertIsNotNone(result["papers"][0]["oa_url"])

    def test_review_rejects_unmatched_quotes(self):
        phrase = "The study design included a matched baseline group."
        docs = [Document(page_content=phrase,metadata={"id":"dir-test","title":"Demo","scope":"PDF 全文","page":3})]
        workspace = {"field":"教育学"}
        request = {"base":"https://api.example.com","key":"test-only-credential","model":"test","share":True}
        model = {"observations":[{"dimension":"方法","judgment":"有匹配对照组。","suggestion":"核对匹配变量。",
                                  "ref":"dir-test","quote":phrase},
                                 {"dimension":"虚假引句","judgment":"未知","suggestion":"未知","ref":"dir-test",
                                  "quote":"This sentence is absent from the document."}]}
        with patch("expert.model_json",return_value=model) as call:
            local,_ = review({**request,"share":False},workspace,docs,"study design")
            self.assertEqual(local["observations"],[])
            call.assert_not_called()
            grounded,refs = review(request,workspace,docs,"study design")
        self.assertEqual(len(grounded["observations"]),1)
        self.assertEqual(refs[grounded["observations"][0]["ref"]]["page"],3)
        self.assertNotIn("test-only-credential",json.dumps(grounded))
