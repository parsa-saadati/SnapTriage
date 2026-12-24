import json
import tempfile
import unittest
from collections import Counter
from email import policy
from email.parser import BytesParser
from io import BytesIO
from pathlib import Path

import httpx
from PIL import Image

from fixtures import load_parts

ROOT = Path(__file__).resolve().parents[1]
INPUTS = ROOT / "fixtures"
PRODUCT = ROOT / "docs" / "product"
IDS = {f"{i:02}" for i in range(1, 21)}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


class ReferenceSet(unittest.TestCase):
    def test_labels_against_reference(self):
        gold = read_json(ROOT / "evaluation/expected.json")
        source = read_json(ROOT / "evaluation/reference-labels.json")
        self.assertEqual(set(source), IDS)
        self.assertEqual(set(gold), IDS)
        severity = {"بحرانی": "Critical", "متوسط": "Medium", "کم": "Low"}
        team = {"بک‌اند": "Backend", "فرانت‌اند": "Frontend", "مالی": "Billing"}
        for case, (label, ref) in source.items():
            with self.subTest(case=case):
                entry = gold[case]
                self.assertTrue(entry["rationale"].strip())
                self.assertEqual(entry["doc_id"], None if ref == "—" else ref)
                if label == "ارجاع انسانی":
                    self.assertEqual(entry["status"], "Needs Human Review")
                    self.assertIsNone(entry["severity"])
                    self.assertIsNone(entry["owner_team"])
                    self.assertTrue(entry["question"].strip())
                else:
                    level, owner = label.split(" / ")
                    self.assertEqual((entry["status"], entry["severity"], entry["owner_team"]),
                                     ("Ready", severity[level], team[owner]))
        self.assertEqual(Counter(r["status"] for r in gold.values()), {"Ready":17, "Needs Human Review":3})
        self.assertEqual(sum(r["severity"] == "Critical" for r in gold.values()), 4)
        self.assertEqual(sum(r["doc_id"] is not None for r in gold.values()), 16)

    def test_all_inputs_serialize_as_operator_multipart(self):
        image_cases = set()
        self.assertEqual({p.name for p in INPUTS.glob("*.input.json")}, {f"{c}.input.json" for c in IDS})
        for case in sorted(IDS):
            with self.subTest(case=case):
                ticket = read_json(INPUTS / f"{case}.input.json")
                parts = load_parts(case)
                request = httpx.Request("POST", "http://test/v1/tickets", files=parts)
                headers = ("Content-Type: " + request.headers["Content-Type"] + "\r\n\r\n").encode()
                parsed = BytesParser(policy=policy.default).parsebytes(headers + request.read())
                fields = {p.get_param("name", header="Content-Disposition"):p for p in parsed.iter_parts()}
                self.assertEqual(set(fields), set(ticket))
                self.assertTrue(set(fields) <= {"description", "image", "log_text"})
                self.assertTrue({"image","log_text"} & set(fields))
                for name in ("description","log_text"):
                    if name in ticket:
                        raw = fields[name].get_payload(decode=True)
                        self.assertEqual(raw.decode(), ticket[name])
                        self.assertTrue(ticket[name].strip())
                        self.assertLessEqual(len(raw), 8192 if name == "description" else 32768)
                if "image" in fields:
                    image_cases.add(case)
                    attachment = fields["image"]
                    self.assertEqual(attachment.get_filename(), "attachment.png")
                    self.assertEqual(attachment.get_content_type(), "image/png")
                    data = attachment.get_payload(decode=True)
                    self.assertEqual(data, (INPUTS / ticket["image"]).read_bytes())
                    self.assertLessEqual(len(data), 5 * 1024**2)
                    with Image.open(BytesIO(data)) as img:
                        self.assertEqual((img.format, img.n_frames), ("PNG", 1))
                        self.assertLessEqual(img.width * img.height, 16_000_000)
                        img.load()
        self.assertEqual(image_cases, {"03","04","06","08","10","13","16","20"})
        self.assertIn("log_text", load_parts("13"))
        self.assertEqual({p.stem for p in (INPUTS / "images").glob("*.png")}, image_cases)

    def test_input_loader_rejects_answer_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            doc = {"description":"test", "log_text":"test", "severity":"Critical"}
            (root / "01.input.json").write_text(json.dumps(doc), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Unexpected field"):
                load_parts("01", root)

    def test_product_catalog(self):
        docs = read_json(PRODUCT / "catalog.json")
        self.assertEqual(set(docs), {f"D{i}" for i in range(1,10)})
        cited = {v["doc_id"] for v in read_json(ROOT / "evaluation/expected.json").values()}
        self.assertEqual(cited - {None}, set(docs))
        self.assertEqual(len({d["url"] for d in docs.values()}), 9)
        self.assertEqual({d["path"] for d in docs.values()}, {p.name for p in PRODUCT.glob("*.md")})
        for key, doc in docs.items():
            with self.subTest(doc=key):
                path = PRODUCT / doc["path"]
                self.assertRegex(doc["url"], rf"^/docs/{path.stem}#[a-z-]+$")
                self.assertGreaterEqual(doc["version"], 1)
                heading, body = path.read_text(encoding="utf-8").split("\n\n", 1)
                self.assertEqual(heading, "# " + doc["title"])
                self.assertTrue(body.strip())
