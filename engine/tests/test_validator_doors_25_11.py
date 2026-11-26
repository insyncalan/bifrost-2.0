"""25-11: the two doors of a gate file: rulesets.validate() (Python, no node) and the machine (XEngine on the folder).
RO = docs/bifrost-2.0-looped-stages-rollout-plan-24-11-26.md, BP = docs/bifrost-2.0-build-plan-24-11.md, D4 and ruling 10 = lang-open-rulings-25-11.md."""
import copy
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import rulesets  # noqa: E402
from bifrost.xengine import XDIR, XEngine  # noqa: E402
from xhelpers import XE  # noqa: E402

ALL = rulesets.load_all()


class Doors(unittest.TestCase):
    """One worker; a reload builds the machine of the folder the same way a start does (worker.mjs)."""

    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp())
        cls.eng = XEngine()

    @classmethod
    def tearDownClass(cls):
        cls.eng.close()
        shutil.rmtree(cls.dir, True)

    def machine(self, **changed):
        """'' when the machine builds on the shipped files with these bodies in their place, else its reason."""
        for g, body in {**ALL, **changed}.items():
            (self.dir / f"{g}.json").write_text(json.dumps(body))
        try:
            self.eng.reload(self.dir)
        except RuntimeError as e:
            return str(e)
        return ""

    def body(self, gate, change):
        b = copy.deepcopy(ALL[gate])
        change(b)
        return b

    def both_refuse(self, gate, change, word):
        b = self.body(gate, change)
        self.assertTrue([p for p in rulesets.validate(b) if word in p], (word, rulesets.validate(b)))
        self.assertIn(word, self.machine(**{gate: b}))

    def both_take(self, gate, change):
        b = self.body(gate, change)
        self.assertEqual((rulesets.validate(b), self.machine(**{gate: b})), ([], ""))


class KnownNames(Doors):
    """RO:82 'counts events known to the machine': the checked-in names are the machine's, neither more nor fewer."""

    def test_the_handled_events_are_the_machines_handlers(self):
        self.assertEqual(sorted(rulesets.HANDLED_EVENTS), sorted(XE.handlers))

    def test_the_names_the_files_bring_complete_the_machines_kinds(self):
        self.assertEqual(sorted(rulesets.known_events(ALL.values())), XE.kinds)

    def test_the_roles_that_may_resolve_a_loop_are_the_machines(self):
        self.assertEqual(sorted(rulesets.LOOP_RESOLVERS), sorted(XE.signers["LOOP_RESOLVED"]))

    def test_the_entry_refusals_are_the_machines(self):
        got = subprocess.run(["node", "--input-type=module", "-e", "import { ENTRY_TESTS } from './machine.mjs'; console.log(JSON.stringify(Object.keys(ENTRY_TESTS)))"], cwd=XDIR, capture_output=True, text=True, check=True).stdout
        self.assertEqual(sorted(rulesets.ENTRY_REFUSALS), sorted(json.loads(got)))

    def test_validate_starts_no_node(self):
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import subprocess\n"
                "def no(*a, **k): raise AssertionError('a process was started')\n"
                "subprocess.Popen = no\n"
                "from bifrost import rulesets\n"
                "assert not any(p for b in rulesets.load_all().values() for p in rulesets.validate(b))\n"
                "b = rulesets.load_all()['PT_MAP_CI']; b['loop']['counts'] = ['CHEK_RED']; assert rulesets.validate(b)\n"
                "assert 'bifrost.xengine' not in sys.modules\n")
        subprocess.run([sys.executable, "-B", "-c", code, str(rulesets.ROOT)], check=True, env={"PATH": "/nonexistent"})


class Counts(Doors):
    def test_an_unknown_name_is_refused_by_both_and_named(self):
        for bad in ("CHEK_RED", "check_red", "CHECK_RED ", "NO_SUCH_EVENT", "constructor", "SIGNER_NOT_HEAD"):
            self.both_refuse("PT_MAP_CI", lambda b: b["loop"].update(counts=["CHECK_RED", bad]), bad)

    def test_an_unknown_name_is_refused_in_every_gate_file(self):
        for g in rulesets.GATES:
            self.both_refuse(g, lambda b: b["loop"].update(counts=["CHEK_RED"]), "CHEK_RED")

    def test_a_handled_event_a_void_line_and_a_keep_line_of_another_file_are_known(self):
        self.both_take("PT_MAP_CI", lambda b: b["loop"].update(counts=["CHECK_RED", "CHECK_SKIPPED", "MERGEABLE_NOT_CLEAN", "BY_EYE_POINT_PENDING"]))

    def test_a_name_the_file_itself_brings_is_known_and_is_unknown_when_its_line_is_dropped(self):
        self.both_take("READ", lambda b: b["loop"].update(counts=["HEAD_MOVED"]))

        def drop(b):
            b["loop"].update(counts=["HEAD_MOVED"])
            b["voided_by"] = [v for v in b["voided_by"] if v["event"] != "HEAD_MOVED"]
        self.both_refuse("READ", drop, "HEAD_MOVED")

    def test_with_the_folders_own_bodies_the_answer_is_the_machines(self):
        # another file brings a new name, or drops the one that is counted: only the bodies of that folder can say
        line = {"event": "NEW_NAME", "text": "t", "to_stage": "stays", "notify": [], "blocked_by": "b", "source": "page"}
        lint = self.body("LINT", lambda b: b["voided_by"].append(line))
        read = self.body("READ", lambda b: b["loop"].update(counts=["NEW_NAME"]))
        self.assertEqual((rulesets.validate(read, {**ALL, "LINT": lint, "READ": read}), self.machine(LINT=lint, READ=read)), ([], ""))
        self.assertTrue(rulesets.validate(read))
        self.assertIn("NEW_NAME", self.machine(READ=read))


class OtherNames(Doors):
    def test_a_role_that_cannot_sign_loop_resolved_resolves_no_loop(self):
        # RO:35 resolved_by = 'roles that may record the way out (event LOOP_RESOLVED)'; CI and the Scheduler may not sign it
        for bad in (["CI"], ["Scheduler"], ["Head", "CI"]):
            self.both_refuse("PT_MAP_CI", lambda b: b["loop"].update(resolved_by=bad), "LOOP_RESOLVED")
        self.both_take("PT_MAP_CI", lambda b: b["loop"].update(resolved_by=["Human", "wanda", "Product Manager"]))

    def test_an_entry_refusal_the_machine_has_no_test_for_is_refused_by_both(self):
        # RO:82 'refuses an unknown event name (as it does for entry refusals today)'
        for bad in ("NO_SUCH", "CREATED", "signer_not_head"):
            self.both_refuse("READ", lambda b: b.update(entry_refusals=[{"event": bad, "text": "t", "blocked_by": "b", "source": "page"}]), bad)
        self.both_take("READ", lambda b: b.update(entry_refusals=[]))


class StageHours(Doors):
    """BP:83 (3.1) 'Stage 0: over 4 h, assign an FDE at once'; BP:84 (3.2) 'Stage 1: every 4 h count tickets in build per FDE': a stage_hours block for 0 or 1 takes the place of both clocks
    (scheduler.due), and the scheduler reads the key with int(). BUILDER.json stage_hours_note: 'Stages 0, 1, 4 and 5 keep the old `timers`'."""

    def test_a_block_for_stage_0_or_1_is_refused_by_both_however_it_is_written(self):
        for k in ("0", "1", "00", "01", "001", " 1", "1 ", "+1", "١", "１", "0_1"):
            self.both_refuse("BUILDER", lambda b: b["stage_hours"].update({k: [1, 2, 3]}), "stage_hours")

    def test_there_is_no_stage_8_and_one_stage_has_one_spelling(self):
        for k in ("8", "02", "2.0", "²", "", "two"):
            self.both_refuse("BUILDER", lambda b: b["stage_hours"].update({k: [1, 2, 3]}), "stage_hours")

    def test_a_block_in_another_gate_file_is_refused_by_both_too(self):
        self.both_refuse("LINT", lambda b: b.update(stage_hours={"0": [1, 2, 3]}), "stage_hours")

    def test_the_other_stages_are_taken(self):
        for k in "234567":
            self.both_take("BUILDER", lambda b: b["stage_hours"].update({k: [1, 2, 3]}))
        self.both_take("BUILDER", lambda b: b.update(stage_hours={}))
        self.both_take("BUILDER", lambda b: b.pop("stage_hours"))


class LoopStage(Doors):
    def test_a_loop_stands_at_the_stage_its_gate_leaves(self):
        # RO:78 'Which file holds a stage's loop: the gate file whose stage_from is that stage'
        for bad in (8, 2, -1, "3", None, 2.5, True):
            self.both_refuse("TAG", lambda b: b["loop"].update(stage=bad), "stage_from")
        self.both_refuse("PT_MAP_CI", lambda b: b["loop"].pop("stage"), "stage_from")
        self.both_refuse("PT_MAP_CI", lambda b: b["loop"].update(stage="3"), "stage_from")       # its own stage as text

    def test_keep_until_is_a_stage(self):
        # D4 (ruled): 'must the build refuse id 8 everywhere | yes'; ruling 10: the ids are 0 to 7
        for bad in (8, 9, -1, 5.5, "5", True, [5], {}):
            self.both_refuse("READ", lambda b: b["loop"].update(keep_until=bad), "keep_until")
        for good in (5, 7, None):
            self.both_take("READ", lambda b: b["loop"].update(keep_until=good))
        self.both_take("READ", lambda b: b["loop"].pop("keep_until"))


GONE = object()
VALUES = [GONE, None, "", " ", "NOBODY", "3", 0, -1, 8, 2.5, True, [], [1], ["NOBODY"], ["CI"], {}, {"a": 1}, {"event": []}, "CI", "Scheduler"]


def paths(o, at=()):
    yield at
    for k, v in (o.items() if isinstance(o, dict) else enumerate(o) if isinstance(o, list) else ()):
        yield from paths(v, at + (k,))


def changed(body, at, value):
    b = copy.deepcopy(body)
    if not at:
        return value
    t = b
    for k in at[:-1]:
        t = t[k]
    if value is GONE:
        del t[at[-1]]
    else:
        t[at[-1]] = copy.deepcopy(value)
    return b


class NothingTheMachineRefusesIsValid(Doors):
    """Every field of two gate files (all the optional blocks are in them), and the top, loop and entry refusals of the others: no wrong value makes validate() raise, and what the machine refuses,
    validate() refuses. (The other way round is not asked: the machine takes many values validate() refuses, the list is in the report of 25-11.)"""

    def test_grid(self):
        bad, n = [], 0
        for g, body in ALL.items():
            for at in paths(body):
                if g not in ("BUILDER", "READ") and len(at) > 1 and at[0] not in ("loop", "entry_refusals", "required_checks", "size_band"):
                    continue
                for v in VALUES + ([[*o, o[0]] for o in [self.old(body, at)] if isinstance(o, list) and o] if at else []):
                    if not at and not isinstance(v, dict):
                        continue
                    b = changed(body, at, v)
                    n += 1
                    try:
                        valid = not rulesets.validate(b)
                    except Exception as e:  # noqa: BLE001
                        bad.append((g, at, "GONE" if v is GONE else v, repr(e)))
                        continue
                    if valid:
                        why = self.machine(**{g: b})
                        if why:
                            bad.append((g, at, "GONE" if v is GONE else v, why[:120]))
        self.assertGreater(n, 5000)
        self.assertEqual(bad, [], f"{len(bad)} of {n}")

    def old(self, body, at):
        for k in at:
            body = body[k]
        return body


if __name__ == "__main__":
    unittest.main()
