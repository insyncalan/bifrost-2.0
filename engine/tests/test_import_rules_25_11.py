"""25-11: (Q18, the Head 03:40, provisional) only a gate event ends an imported row's imported state; (Lang list 8) a second import of the same hold or pin keeps its time; (Lang F5) the machine refuses gate files
with a stage that does not exist (8, -3, 'x'). LIMIT: which events are gate events is read from the gate files: a name that is only ever in not_voided_by, with no data of its own, is not one."""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger, rulesets  # noqa: E402
from bifrost.xengine import XEngine  # noqa: E402
from xhelpers import H1, XE  # noqa: E402

SIGNER = {"CHASE": "Scheduler", "STALLED": "Scheduler", "SHARD_FAILED": "CI", "ARGOS_RESULT": "CI", "ACTIVITY": "FDE", "MERGE_REFUSED": "Head", "REVIEW_CHANGES": "FDE", "BY_EYE_NOTE": "Head", "HEADER_EDITED": "FDE"}
DATA = {"ACTIVITY": {"what": "a push"}, "ARGOS_RESULT": {"result": "red"}, "BY_EYE_NOTE": {"point": "AP1"}}


def imported(stage, **over):
    con = db.migrate(db.connect())
    importer.import_rows(con, [dict({"row": 9, "stage": stage, "title": "t", "owner": "cap", "release": "1.3", "src": "x"}, **over)], "f.json", 1_700_000_000, XE)
    return con


def send(con, by, ev, ref, ts=1_700_000_100):
    return ledger.submit(con, {"ticket": "9", "event": ev, "signed_by": by, "order_ref": ref, "ts": ts}, XE)


def ctx(con):
    return json.loads(con.execute("SELECT snapshot FROM tickets").fetchone()[0])["context"]


class Stages(unittest.TestCase):
    def test_the_machine_refuses_a_stage_that_does_not_exist(self):
        for gate, change in (("READ", lambda r, v: r.update(stage_from=v)), ("READ", lambda r, v: r.update(stage_to=v)), ("READ", lambda r, v: r["voided_by"][0].update(to_stage=v))):
            for v in (8, -3, "x", 2.5, True, None):
                d = tempfile.mkdtemp()
                self.addCleanup(shutil.rmtree, d, True)
                for f in (ROOT / "rulesets").glob("*.json"):
                    shutil.copy(f, d)
                p = Path(d) / f"{gate}.json"
                rs = json.loads(p.read_text())
                change(rs, v)
                p.write_text(json.dumps(rs))
                with self.assertRaises(RuntimeError, msg=str(v)) as e:
                    XEngine(d)
                self.assertIn("stage", str(e.exception))


if __name__ == "__main__":
    unittest.main()
