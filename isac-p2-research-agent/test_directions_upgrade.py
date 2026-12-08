import base64
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import directions


def text_pdf(text):
    stream = f"BT /F1 12 Tf 36 90 Td ({text}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 120] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, content in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf.extend(f"{number} 0 obj\n".encode() + content + b"\nendobj\n")
    xref = len(pdf)
    pdf.extend(b"xref\n0 6\n0000000000 65535 f \n")
    for offset in offsets:
        pdf.extend(f"{offset:010d} 00000 n \n".encode())
    pdf.extend(f"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return bytes(pdf)


class DirectionUpgradeTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        config = patch.dict("os.environ", {"INDEX_DIR": folder.name})
        config.start()
        self.addCleanup(config.stop)

    def test_collection_upload_replacement_and_isolation(self):
        a, b = [directions.workspaces({"action":"create","idea":idea})["id"] for idea in ("RIS", "P2")]
        metadata = {"doi":"HTTPS://DOI.ORG/10.12345/TEST", "title":"Wideband RIS", "year":2025}
        saved = directions.workspaces({"action":"save_paper", "id":a, "paper":metadata})
        self.assertEqual(saved["papers"][0]["doi"], "10.12345/test")
        self.assertIsNone(saved["papers"][0]["file"])
        same = directions.workspaces({"action":"save_paper", "id":a, "paper":metadata})
        self.assertEqual(saved["revision"], same["revision"])
        directions.workspaces({"action":"save_paper", "id":b, "paper":metadata})

        def upload(blob, name="measurement.pdf"):
            return directions.workspaces({"action":"upload", "id":a, "name":name, "doi":"doi:10.12345/test",
                                         "content":base64.b64encode(blob).decode()})

        original = text_pdf("Calibration positions in the first draft")
        first = upload(original)
        file = first["papers"][0]["file"]
        self.assertEqual(file["title"], "Wideband RIS")
        self.assertEqual(directions.paper_pdf(a, file["digest"]), original)
        self.assertIsNone(directions.paper_pdf(b, file["digest"]))
        self.assertEqual(upload(original, "same-bytes.pdf")["revision"], first["revision"])
        with directions.db() as conn:
            found = directions.excerpts(conn, a, "calibration", limit=1)[0]
        self.assertEqual(found["url"], file["url"] + "#page=1")
        self.assertEqual(found["scope"], "PDF 全文")
        self.assertIn("first draft", found["text"])

        replacement = text_pdf("Updated validation locations in the measured dataset")
        latest = upload(replacement)
        self.assertEqual(len(latest["file_details"]), 1)
        self.assertIsNone(directions.paper_pdf(a, file["digest"]))
        current_file = latest["papers"][0]["file"]
        self.assertEqual(directions.paper_pdf(a, current_file["digest"]), replacement)
        self.assertIsNone(directions.workspaces({"action":"get", "id":b})["papers"][0]["file"])
        docs = directions.direction_documents(a, "10.12345/test")
        self.assertEqual(len(docs), 1)
        self.assertIn("Updated validation", docs[0].page_content)

    def test_migrates_old_index_and_restores_pdf_by_reupload(self):
        original = text_pdf("Legacy indexed evidence")
        digest = hashlib.sha256(original).hexdigest()
        with sqlite3.connect(self.folder / "directions.sqlite") as conn:
            conn.executescript("""
              CREATE TABLE topics(id TEXT PRIMARY KEY, idea TEXT, revision INTEGER DEFAULT 0, last TEXT);
              CREATE TABLE files(topic TEXT,name TEXT,digest TEXT,pages TEXT,PRIMARY KEY(topic,name),UNIQUE(topic,digest));
              CREATE TABLE history(topic TEXT,revision INTEGER,note TEXT,report TEXT,PRIMARY KEY(topic,revision));
              INSERT INTO topics VALUES ('legacy','old idea',3,'{"plan":{"steps":["keep"]}}');
              INSERT INTO history VALUES ('legacy',3,'old request','{"plan":{"steps":["keep"]}}');
            """)
            conn.execute("INSERT INTO files VALUES (?,?,?,?)",
                         ("legacy","old.pdf",digest,json.dumps(["Legacy indexed evidence"])))
        state = directions.workspaces({"action":"get", "id":"legacy"})
        self.assertEqual(state["history"][0]["note"], "old request")
        self.assertEqual(state["constraints"], [])
        self.assertEqual(state["revision"], 3)
        self.assertIsNone(state["file_details"][0]["url"])
        with directions.db() as conn:
            self.assertTrue(directions.excerpts(conn, "legacy", "evidence"))
        restored = directions.workspaces({"action":"upload","id":"legacy","name":"old.pdf",
                                          "content":base64.b64encode(original).decode()})
        self.assertEqual(restored["files"], ["old.pdf"])
        self.assertEqual(directions.paper_pdf("legacy",digest), original)
        self.assertEqual(restored["report"], state["report"])

    def test_versions_keep_long_term_constraints_and_reject_stale_writes(self):
        direction = directions.workspaces({"action":"create","idea":"RIS"})
        topic = direction["id"]
        first = directions.save_plan(topic,0,"no hardware",{"plan":{"steps":["find data"]}}, ["无硬件"])
        latest = directions.save_plan(topic,first["revision"],"three years",{"plan":{"steps":["filter years"]}})
        self.assertEqual(latest["constraints"], ["无硬件"])
        self.assertEqual([row["revision"] for row in latest["history"]], [1,2])
        self.assertEqual(latest["history"][0]["report"]["plan"]["steps"], ["find data"])
        with self.assertRaises(directions.DiscoveryError):
            directions.save_plan(topic,0,"stale",{})
