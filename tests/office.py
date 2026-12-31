"""One office for the tests: the real API, workflow and database. Only the AI models are replaced, by what they read before."""
import json

import psycopg
from fastapi.testclient import TestClient

from api.main import create_app
from api.settings import Settings
from core.clock import clock
from db.seed_demo import seed
from evaluation.demo import build
from evaluation.readers.report import ANSWERS
from evaluation.readers.run import FILES, READINGS
from workers.readers import fields
from workers.readers.reader_a import ReaderDown
from workers.readers.shapes import Line, Reading
from workers.workflow import Worker

PASSWORD = "a long demo password"
STEPS = ["open", "read_a", "read_b", "interpret", "check"]
BY_SHA = {a["sha256"]: f for f, a in ANSWERS.items()}


def kept(name: str):
    """A reader that repeats what the real one read in the reading test."""
    lines = json.loads((READINGS / f"{name}.json").read_text(encoding="utf-8"))["files"]

    def read(path):
        found = [Line(*l) for l in lines[BY_SHA[path.stem]]["lines"]]
        return Reading(name.upper(), fields.find(found), found, f"kept {name}")
    return read


def down(path):
    raise ReaderDown("not running")


def understands(texts, order):
    """Stands in for the LLM, whose own answers are measured by evaluation/interpreter.py."""
    rows = [("maintenance", "Entretien clim") if "Entretien clim" in t else ("not_sure", "") for t in texts]
    return json.dumps({"lines": [{"line": n, "nature": nature, "quote": q, "certainty": 1.0} for n, (nature, q) in enumerate(rows, 1)]})


class Office:
    """One database, one API and one worker, used by one person."""
    def __init__(self, admin_url, logins, files):
        seed(admin_url, PASSWORD, build.REFERENCE)
        self.admin_url, self.files = admin_url, files
        self.app = create_app(Settings(logins["api"].replace("postgresql://", "postgresql+psycopg://"), (), False, files, clock("2027-01-20")))
        self.owner, self.assistant = (self.client(f"{n}@demo.example") for n in ("responsable", "assistant"))
        self.companies = {c["tax_id"]: c["id"] for c in self.owner.get("/v1/companies").json()}
        self.worker = Worker(logins["worker"], files, {"read_a": kept("a"), "read_b": kept("b")}, clock("2027-01-20"), delays=(0, 0, 0),
                             interpreter=understands, model="test")

    def client(self, email):
        c = TestClient(self.app)
        assert c.post("/v1/session", json={"email": email, "password": PASSWORD}).status_code == 204
        return c

    def url(self, company="0000001AAM000"):
        return f"/v1/companies/{self.companies[company]}"

    def upload(self, content: bytes, name="facture.pdf", company="0000001AAM000", client=None):
        return (client or self.owner).post(self.url(company) + "/documents", content=content, headers={"X-File-Name": name})

    def send(self, file: str) -> str:
        r = self.upload((FILES / file).read_bytes(), file, ANSWERS[file]["company_tax_id"])
        assert r.status_code == 201, r.text
        return r.json()["id"]

    def run(self, steps=STEPS, limit=1000) -> int:
        with self.worker.connect() as c:
            for n in range(limit):
                if not self.worker.run_next(c, steps):
                    return n
        return limit

    def get(self, id, company="0000001AAM000"):
        return self.owner.get(f"{self.url(company)}/invoices/{id}").json()

    def sql(self, q, *args):
        with psycopg.connect(self.admin_url, autocommit=True) as c:
            r = c.execute(q, args)
            return r.fetchall() if r.description else None

    def clean(self):
        self.worker.interpreter = understands
        self.sql("TRUNCATE proposal, workflow_job, field_reading, invoice, document CASCADE")
        self.sql("UPDATE supplier SET usual_account = NULL")
        self.sql("DELETE FROM past_purchase WHERE ref NOT LIKE 'demo-%%'")
        self.sql("DELETE FROM supplier s WHERE NOT EXISTS (SELECT 1 FROM past_purchase p WHERE p.company_id = s.company_id AND p.supplier_tax_id = s.tax_id)")
        self.worker.readers = {"read_a": kept("a"), "read_b": kept("b")}
