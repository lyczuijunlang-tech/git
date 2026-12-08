import unittest
from pathlib import Path

from langchain_core.documents import Document

from p2_evidence import LI_ACCEPTED_SHA256, li_body_fields, project_evidences


class BodyEvidenceTests(unittest.TestCase):
    def test_reference_pages_and_document_identity(self):
        def chunk(text, page, identifier, digest=LI_ACCEPTED_SHA256):
            return Document(
                page_content=text,
                metadata={
                    "id": identifier,
                    "page": page,
                    "url": f"/api/paper/{digest}#page={page}",
                },
            )

        docs = [
            chunk("decision variables (26a); sum of the traces", 1, "abstract"),
            chunk("decision variables (26a); sum of the traces", 7, "other", "0" * 64),
            chunk("decision variables (26a); sum of the traces", 7, "tracking"),
            chunk("(10b)–(10h); minimum detection reliability", 5, "constraints"),
        ]
        rows = li_body_fields(docs)
        self.assertEqual(set(rows), {"优化变量", "目标函数", "约束"})
        self.assertEqual([rows[label][1].metadata["page"] for label in rows], [7, 7, 5])
        self.assertEqual(len({doc.metadata["id"] for _, doc in rows.values()}), 3)
        self.assertFalse(li_body_fields(docs[:2]))

    def test_missing_stage_model_has_no_curated_claims(self):
        self.assertEqual(project_evidences(Path("missing/model.py"), "stage"), {})


if __name__ == "__main__":
    unittest.main()
