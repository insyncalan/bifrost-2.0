"""26-11, Lang: X.2 strict gate files, the two readers refuse with ONE line, its EXACT per-cause words. Version e = d (md5 c479cf20) + the rows of Parker 26-11 14:12 (R-P6 file name, R-P7 depth, both [P], below) in place of the file-name LIMIT rows. Follows test_lang_x2_one_source_26_11b.py (md5 55b0d7fa),
which asserted only that the two lines are equal; this one pins the words.
Ruling, Jarvis X.2/8.1, 26-11 11:03, WO-M23230 (verbatim):
  "BOTH readers refuse EVERY malformed gate file with the SAME refusal line (readapi answers 503 with it; generate.mjs exits non-zero with it). Strict schema,
  one rule: gate missing -> refuse; gate not the expected type (e.g. a list) -> refuse (readapi must not crash); unknown extra gate -> refuse; stage_to must be a
  whole JSON integer (7.0 -> refuse, no coercion). Neither reader 'serves a default' (no TAG 7 fallback). One shared case table pinned by tests in both readers
  (same 4 cases + one good file each). R4: list any existing assert this flips."
Ruling, Jarvis 26-11 11:23, WO-M23268 (verbatim):
  "(1) Use your patch's per-cause words ('<FILE>: not JSON', '<FILE>: "stage_to" is not a whole number 0 to 7', 'no gate file for TAG'), byte-identical in readapi
  and generate.mjs; that IS 'the same line' of my 11:03. Readapi stays 503. (2) Two files for the same gate: REFUSE (no fallback = no picking one), same words in
  both, add it to your table. (3) loadRulesets (machine, worker, diagram) and rulesets.load_all: NOT in this change; my 11:03 named readapi and generate.mjs only.
  List them in your report as a follow-up for Hawkeye. R4: your own test_lang_x2_regions:115 you move; Hawkeye's test_x2_readapi_one_source_26_11.py :140, :168,
  :184 (x6) need Romanoff's sign, asked now. One change, sha + Ran/OK line to her."
Check, Jarvis 26-11 11:23, WO-M23271 (verbatim, as relayed):
  "local rulesets.py:84 allows to_stage 0..8 or 'stays', your new words say 0 to 7. Fact from the tower ledger: stages are 0..8 (ledger.py:17-18 ...). So stage 8
  (Released) IS valid: use ONE range 0 to 8 (+ 'stays' if rulesets.py keeps it) in readapi, generate.mjs and the words, unless Hawkeye's code shows a different truth
  (then report it, do not pick). Add boundary cases: 8 accepted, 9 refused (and -1 refused)."
Range RULED, Romanoff as PM, 26-11 12:01-12:02 (relayed by Wanda, WO-M23353), verbatim:
  "X.2 range is 0-7 (stage 8 refused; rulesets.py :49-50, :84-85 move in the same change; add 7 OK / 8 refused for stage_to and to_stage)"
At Hawkeye's head b83ebb3 the range is already 0 to 7 everywhere, so rulesets.py has nothing to move:
  bifrost/rulesets.py:151-153  stage_from/stage_to: int, not bool, 0 <= x <= 7, "must be a stage number 0 to 7"
  bifrost/rulesets.py:210-212  voided_by[].to_stage: "stays" or int 0 <= x <= 7, "must be a stage 0 to 7 or 'stays'" ('stays' kept, and tested here)
  The lines the ruling names, rulesets.py :49-50 (0 to 8, stage_from/stage_to) and :84-85 (0 to 8 or 'stays', to_stage), are in /home/creaite/bifrost2/bifrost/rulesets.py,
  another tree; at b83ebb3 rulesets.py:49-50 is load_all and :84-85 is loop.same/loop.cap.
  bifrost/common.py:7-11, xstate/core.mjs:4-6  STAGE_NAMES 0..7 (6 Merged, 7 Released, "eight stages, no hole"); RETIRED_STAGES = () (common.py:11)
  xstate/generate.mjs:48 (b83ebb3)  stageId 0..7;  rulesets/schema.json stage_to minimum 0, maximum 7
  tests/test_ledger_engine_1_8.py:44-45  set(range(8)) all reached, assertNotIn(8, seen) (the test's name still says "0_to_8")
Boundary rows: stage_to 0 and 7 accepted, 8, -1, 7.0 and "stays" refused; voided_by[].to_stage 7 and "stays" accepted, 8, -1 and 7.0 refused.

Rows from Hawkeye's read of v1 (from-hawkeye/Hawkeye-x2-strict-read-v1-26-11.md, md5 0cc99bd7), "hawkeye" basis: a byte that is no UTF-8 (the generator accepted it);
a folder or a dangling link named X.json (two different lines); stage_from 9 and an unknown key, top level and nested (readapi accepted, the generator said
"PROBLEMS:"); stage_to true (his mutant M2) and NaN/Infinity (his mutant M4). Whether "strict schema" covers the rest of schema.json (version, kind, ...) is
QUESTION FOR THE HEAD: only stage_from and the keys the machine reads (rulesets.KEYS = generate.mjs KEYS) are added here.

The two readers: bifrost/readapi.py (make_server -> /api/gates) and xstate/generate.mjs (`node generate.mjs <dir>`, its command line).
THE LINE: L = WORDS % why, WORDS below (readapi.REFUSAL at b83ebb3, the generator prints the same). Each case pins `why` exactly.
For each malformed case: readapi raises nothing; srv.refused == L; GET /api/gates == (503, {"ok": false, "error": L}); the generator exits non-zero and L is one of
its stderr lines, byte for byte. For each good case: both accept, the same {gate: stage} map, what the files say.
Two files for one gate (11:23 (2)): the words are the patch's existing per-cause line '<FILE>: gate <GATE> is also in <FILE>' (the file read second, in sorted
name order, names the one read first): 11:23 (1) says to use the patch's per-cause words, so no new words are made for it.
LIMITS, Romanoff as PM, 26-11 13:27 (relayed by Wanda, WO-M23582), verbatim:
  "the 3 reader disagreements (5000-digit int, lone-surrogate keys) go in your table as LIMIT (Python validate is the gate; JS being looser is no fault); GATE_REACHED
  core.mjs:13 is a LIMIT, no change."
Found by running both readers over ~150 inputs (Parker's non-author read, relayed 13:27, named the first two). Disagreements, each a LIMIT row below (class LimitRows): readapi
(Python) is the gate and its words are asserted; what generate.mjs says is recorded and asserted too, so a change on either side shows.
  1. An integer of more than 4300 digits (stage_to, stage_from, to_stage, or any value): Python json.loads raises "Exceeds the limit (4300 digits)" -> '<F>: not JSON'; JS reads it
     as Infinity and refuses under the words of the key that holds it. Both refuse. (4300 digits exactly: both give the same words, a CASES row.)
  2. A lone surrogate (\\ud800) in a key or in "gate": Python writes the character in 'unknown key "..."', JS writes the escape. Both refuse; the bytes differ.
  3. (closed in e) a gate file whose NAME is not UTF-8: no LIMIT any more, both readers refuse it, see R-P6 below.
  4. GATE_REACHED, xstate/core.mjs:13: a LIMIT, no change (a table read by tests only; core.mjs:11-12 says so).
Parker (PM since Alan 13:51), rulings on X.2 strict v3, 26-11 14:12 (WO-M23806), both provisional [P], verbatim:
  "R-P6 (a) [P]: DEFECT, fix in this change. X.2's point is one strict reading: readapi and generate.mjs give the same answer on the same file. A rule file whose FILE NAME is not UTF-8
  is refused by BOTH, with the same words, e.g. "<name as bytes, escaped>: file name is not UTF-8", before its content is read. Done means: one test per reader on the same such file,
  both refuse with the same words; a good UTF-8 name still loads in both."
  "R-P7 (b) [P]: FIX IN THIS CHANGE, not a follow-up (a crash with no refusal line is not strict). One depth cap, the same number in both readers, set well under what either can reach:
  100 levels (rule files today are a few levels deep). Deeper than the cap: both refuse "<f>: nested too deep (over 100 levels)", no RecursionError/RangeError. Done means: tests at 100
  (loads in both), 101 and 10000 (both refuse with that line), in both readers."
Words used: the name is shown as its bytes, each byte that is not printable ASCII (0x20 to 0x7e) or is a backslash written \\xHH (lower-case hex): b"\\xff.json" -> '\\xff.json: file name is not UTF-8'
(the same text in both readers). Depth = [ and { open at once, strings skipped, the top-level object is level 1; the check is a plain scan before any parse.
The generator's stderr is split on "\\n" only (str.splitlines also splits on U+2028 and U+0085, which a key may hold).
Scratch copies only; the shipped rulesets/ is read, never written. No server is left open (shutdown + server_close)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import readapi, rulesets  # noqa: E402
from test_readapi_8_1 import populate  # noqa: E402

WORDS = "the gate files cannot be read: %s. The read API answers nothing until it is started on gate files it can read (no gate's stage is taken from anywhere else)"
STAGE_TO = '"stage_to" is not a whole number 0 to 7'                       # the range: Romanoff 26-11 12:01-12:02 (docstring)
TO_STAGE = 'voided_by: "to_stage" is not a whole number 0 to 7 or "stays"'


def _edit(name, fn):
    def go(d):
        b = json.loads((d / name).read_text(encoding="utf-8"))
        fn(b)
        (d / name).write_text(json.dumps(b, indent=2), encoding="utf-8")
    return go


def _add(name, gate, stage_to):
    def go(d):
        b = json.loads((d / "READ.json").read_text(encoding="utf-8"))
        b.update(gate=gate, stage_to=stage_to)
        (d / name).write_text(json.dumps(b), encoding="utf-8")
    return go


def _stage_to_float(d):
    t = (d / "TAG.json").read_text(encoding="utf-8")
    assert '"stage_to": 7,' in t, "TAG.json no longer holds the text the case edits"
    (d / "TAG.json").write_text(t.replace('"stage_to": 7,', '"stage_to": 7.0,', 1), encoding="utf-8")


def _not_json(d):
    (d / "TAG.json").write_text('{"gate": "TAG", "stage_to": 7,', encoding="utf-8")


def _drop(name):
    return lambda d: (d / name).unlink()


def _text(name, old, new):
    """TAG.json's own text with `old` (which must be there) replaced once by `new`: the cases JSON cannot write (7.0, NaN, a key twice, a BOM, bad bytes)."""
    def go(d):
        t = (d / name).read_bytes()
        assert old in t, "%s no longer holds the text the case edits" % name
        (d / name).write_bytes(t.replace(old, new, 1))
    return go


def _wrap(name):
    return lambda d: (d / name).write_bytes(b"[" + (d / name).read_bytes() + b"]")


def _folder(name):
    return lambda d: (d / name).mkdir()


def _dangling(name):
    return lambda d: os.symlink(d / "no-such-file", d / name)


DEEP = "TAG.json: nested too deep (over 100 levels)"


def _named(name, good):
    """A file named `name` (bytes) in the copy: TAG.json's own body and TAG.json removed (good), else the body `{`."""
    def go(d):
        body = (d / "TAG.json").read_bytes() if good else b"{"
        if good:
            (d / "TAG.json").unlink()
        with open(os.fsencode(str(d)) + b"/" + name, "wb") as f:
            f.write(body)
    return go


def _named_move(old, new):
    return lambda d: (d / old).rename(d / new)


def _deep(n):
    """TAG.json with "recorded_as" (a free value, read by no check) holding lists nested so that the whole file is `n` levels deep (the top-level object is level 1). Written as text: json.dumps would recurse."""
    def go(d):
        b = json.loads((d / "TAG.json").read_text(encoding="utf-8"))
        b["recorded_as"] = "@@"
        t = json.dumps(b, indent=2)
        assert t.count('"@@"') == 1
        (d / "TAG.json").write_text(t.replace('"@@"', "[" * (n - 1) + "]" * (n - 1)), encoding="utf-8")
    return go


# THE shared case table: (name, basis, change, why). basis: "ruled" = 11:03's four; "strict" = malformed by its rules; "ruled_1123" = 11:23 (1)/(2);
# "range" = boundary rows of the range ruled 0 to 7 (Romanoff 12:01-12:02); "hawkeye" = the rows of Hawkeye's read of v1 (docstring); "parker" = R-P6 / R-P7 (docstring).
CASES = (
    ("gate_missing", "ruled", _edit("TAG.json", lambda b: b.pop("gate")), 'TAG.json: no "gate"'),
    ("gate_list", "ruled", _edit("TAG.json", lambda b: b.update(gate=["TAG"])), 'TAG.json: "gate" is not a gate name (a string)'),
    ("gate_unknown_extra", "ruled", _add("SECOND_READ.json", "SECOND_READ", 3), 'SECOND_READ.json: unknown gate "SECOND_READ"'),
    ("stage_to_float", "ruled", _stage_to_float, "TAG.json: " + STAGE_TO),
    ("not_json", "strict", _not_json, "TAG.json: not JSON"),
    ("gate_number", "strict", _edit("TAG.json", lambda b: b.update(gate=8)), 'TAG.json: "gate" is not a gate name (a string)'),
    ("gate_unknown", "strict", _edit("TAG.json", lambda b: b.update(gate="TAGX")), 'TAG.json: unknown gate "TAGX"'),
    ("stage_to_string", "strict", _edit("TAG.json", lambda b: b.update(stage_to="7")), "TAG.json: " + STAGE_TO),
    ("gate_file_absent", "ruled_1123", _drop("TAG.json"), "no gate file for TAG"),
    ("two_same_gate", "ruled_1123", _add("READ_COPY.json", "READ", 6), "READ_COPY.json: gate READ is also in READ.json"),
    ("two_same_gate_same_stage", "ruled_1123", _add("AREAD.json", "READ", 5), "READ.json: gate READ is also in AREAD.json"),
    ("stage_to_8", "range", _edit("TAG.json", lambda b: b.update(stage_to=8)), "TAG.json: " + STAGE_TO),
    ("stage_to_minus_1", "range", _edit("LINT.json", lambda b: b.update(stage_to=-1)), "LINT.json: " + STAGE_TO),
    ("stage_to_stays", "range", _edit("TAG.json", lambda b: b.update(stage_to="stays")), "TAG.json: " + STAGE_TO),
    ("to_stage_8", "range", _edit("TAG.json", lambda b: b["voided_by"][1].update(to_stage=8)), "TAG.json: " + TO_STAGE),
    ("to_stage_minus_1", "range", _edit("TAG.json", lambda b: b["voided_by"][1].update(to_stage=-1)), "TAG.json: " + TO_STAGE),
    ("to_stage_float", "range", _text("TAG.json", b'"to_stage": 7,', b'"to_stage": 7.0,'), "TAG.json: " + TO_STAGE),
    ("to_stage_true", "range", _edit("TAG.json", lambda b: b["voided_by"][1].update(to_stage=True)), "TAG.json: " + TO_STAGE),
    ("to_stage_absent", "range", _edit("TAG.json", lambda b: b["voided_by"][1].pop("to_stage")), "TAG.json: " + TO_STAGE),
    ("not_utf8", "hawkeye", _text("TAG.json", b'"TAG"', b'"TAG", "approves": "\xff"'), "TAG.json: not UTF-8"),
    ("bom", "hawkeye", _text("TAG.json", b"{", b"\xef\xbb\xbf{"), "TAG.json: not JSON"),
    ("a_folder_named_json", "hawkeye", _folder("ZZ.json"), "ZZ.json: cannot be read"),
    ("a_dangling_link_named_json", "hawkeye", _dangling("ZZ.json"), "ZZ.json: cannot be read"),
    ("stage_from_9", "hawkeye", _edit("TAG.json", lambda b: b.update(stage_from=9)), 'TAG.json: "stage_from" is not a whole number 0 to 7'),
    ("stage_from_float", "hawkeye", _text("TAG.json", b'"stage_from": 7,', b'"stage_from": 7.0,'), 'TAG.json: "stage_from" is not a whole number 0 to 7'),
    ("unknown_key_top", "hawkeye", _edit("TAG.json", lambda b: b.update(colour=1)), 'TAG.json: unknown key "colour"'),
    ("unknown_key_holding_7_0", "hawkeye", _text("TAG.json", b'"gate": "TAG",', b'"gate": "TAG", "x": {"stage_to": 7.0},'), 'TAG.json: unknown key "x"'),
    ("unknown_key_in_loop", "hawkeye", _edit("TAG.json", lambda b: b["loop"].update(colour=1)), 'TAG.json: loop: unknown key "colour"'),
    ("stage_to_true", "hawkeye", _edit("TAG.json", lambda b: b.update(stage_to=True)), "TAG.json: " + STAGE_TO),
    ("stage_to_nan", "hawkeye", _text("TAG.json", b'"stage_to": 7,', b'"stage_to": NaN,'), "TAG.json: not JSON"),
    ("stage_to_infinity", "hawkeye", _text("TAG.json", b'"stage_to": 7,', b'"stage_to": Infinity,'), "TAG.json: not JSON"),
    ("stage_to_7e0", "hawkeye", _text("TAG.json", b'"stage_to": 7,', b'"stage_to": 7e0,'), "TAG.json: " + STAGE_TO),
    ("stage_to_twice_7_then_7_0", "hawkeye", _text("TAG.json", b'"stage_to": 7,', b'"stage_to": 7, "stage_to": 7.0,'), "TAG.json: " + STAGE_TO),
    ("int_4300_digits_stage_to", "limit", _text("TAG.json", b'"stage_to": 7,', b'"stage_to": ' + b"1" * 4300 + b","), "TAG.json: " + STAGE_TO),
    ("unknown_keys_in_utf16_order", "hawkeye", _text("TAG.json", b'"gate": "TAG",', '"gate": "TAG", "\uffff": 1, "\U0001F600": 2,'.encode()), 'TAG.json: unknown key "\U0001F600"'),   # JS sort is UTF-16: the astral key (D83D) before U+FFFF; kills a Python sort by code point
    ("top_level_list", "hawkeye", _wrap("TAG.json"), "TAG.json: not a JSON object"),
    ("file_name_not_utf8_bad_content", "parker", _named(b"\xff.json", False), "\\xff.json: file name is not UTF-8"),
    ("file_name_not_utf8_good_content", "parker", _named(b"\xff.json", True), "\\xff.json: file name is not UTF-8"),
    ("file_name_not_utf8_before_content_of_an_earlier_file", "parker", lambda d: (_named(b"\xff.json", True)(d), (d / "BUILDER.json").write_bytes(b"{")), "\\xff.json: file name is not UTF-8"),
    ("file_name_not_utf8_escape_backslash_and_ascii", "parker", _named(b"a\\b\xc3(.json", True), "a\\x5cb\\xc3(.json: file name is not UTF-8"),
    ("file_name_not_utf8_first_of_two_by_bytes", "parker", lambda d: (_named(b"\xfe.json", True)(d), _named(b"\xff.json", False)(d)), "\\xfe.json: file name is not UTF-8"),
    ("file_name_not_utf8_valid_bytes_are_escaped_too", "parker", _named(b"\xc3\xa9\x80.json", True), "\\xc3\\xa9\\x80.json: file name is not UTF-8"),
    ("depth_101", "parker", _deep(101), DEEP),
    ("depth_10000", "parker", _deep(10000), DEEP),
    ("depth_10000_unclosed_not_json", "parker", _text("TAG.json", b"{", b"{" + b'"recorded_as": ' + b"[" * 10000 + b","), DEEP),
    ("depth_102_in_an_object_chain", "parker", _text("TAG.json", b'"recorded_as": [', b'"recorded_as": [' + b'{"a": ' * 100 + b"1" + b"}" * 100 + b","), DEEP),
)

# good rows: (name, change, {gate: stage} the map must hold beyond the shipped one)
GOOD = (
    ("shipped", None, {}),
    ("stage_to_0", _edit("LINT.json", lambda b: b.update(stage_to=0)), {"LINT": 0}),
    ("stage_to_7", _edit("READ.json", lambda b: b.update(stage_to=7)), {"READ": 7}),
    ("to_stage_7", _edit("LINT.json", lambda b: b["voided_by"][0].update(to_stage=7)), {}),
    ("to_stage_stays", _edit("TAG.json", lambda b: b["voided_by"][1].update(to_stage="stays")), {}),
    ("stage_to_twice_7_0_then_7", _text("TAG.json", b'"stage_to": 7,', b'"stage_to": 7.0, "stage_to": 7,'), {"TAG": 7}),
    ("file_name_utf8_not_ascii", _named_move("TAG.json", "\u00e4\U0001F600.json"), {"TAG": 7}),
    ("depth_100", _deep(100), {"TAG": 7}),
    ("depth_99", _deep(99), {"TAG": 7}),
    ("brackets_in_a_string_are_no_depth", _text("TAG.json", b'"approves": "', b'"approves": "' + b"[{" * 500 + b'\\" '), {"TAG": 7}),
)

def _big(key_text, n=5000):
    return _text("TAG.json", key_text, key_text.split(b":")[0] + b": " + b"1" * n + b",")


UNK_X = '"gate": "TAG", "x": '
# LIMIT rows: (name, change, readapi's why (the gate), generator's why or None when it must accept/refuse differently, see check_limit)
LIMITS = (
    ("int_5000_digits_stage_to", _big(b'"stage_to": 7,'), "TAG.json: not JSON", "TAG.json: " + STAGE_TO),
    ("int_5000_digits_stage_from", _big(b'"stage_from": 7,'), "TAG.json: not JSON", 'TAG.json: "stage_from" is not a whole number 0 to 7'),
    ("int_5000_digits_to_stage", _big(b'"to_stage": 7,'), "TAG.json: not JSON", "TAG.json: " + TO_STAGE),
    ("int_5000_digits_negative", _text("TAG.json", b'"stage_to": 7,', b'"stage_to": -' + b"1" * 5000 + b","), "TAG.json: not JSON", "TAG.json: " + STAGE_TO),
    ("int_5000_digits_in_unknown_key", _text("TAG.json", b'"gate": "TAG",', b'"gate": "TAG", "x": ' + b"1" * 5000 + b","), "TAG.json: not JSON", 'TAG.json: unknown key "x"'),
    ("lone_surrogate_key_top", _text("TAG.json", b'"gate": "TAG",', b'"gate": "TAG", "\\ud800": 1,'), 'TAG.json: unknown key "\ud800"', 'TAG.json: unknown key "\\ud800"'),
    ("lone_surrogate_key_in_loop", _text("TAG.json", b'"loop": {', b'"loop": {"\\udc00x": 1,'), 'TAG.json: loop: unknown key "\udc00x"', 'TAG.json: loop: unknown key "\\udc00x"'),
    ("lone_surrogate_key_in_voided_by", _text("TAG.json", b'"to_stage": 7,', b'"to_stage": 7, "\\ud800": 1,'), 'TAG.json: voided_by: unknown key "\ud800"', 'TAG.json: voided_by: unknown key "\\ud800"'),
    ("lone_surrogate_in_gate", _text("TAG.json", b'"gate": "TAG"', b'"gate": "\\ud800"'), 'TAG.json: unknown gate "\ud800"', 'TAG.json: unknown gate "\\ud800"'),
    ("surrogate_pair_then_lone_high", _text("TAG.json", b'"gate": "TAG",', b'"gate": "TAG", "\\ud83d\\ude00\\ud83d": 1,'), 'TAG.json: unknown key "\U0001F600\ud83d"', 'TAG.json: unknown key "\U0001F600\\ud83d"'),
)


def _get(port, path):
    try:
        r = urllib.request.urlopen("http://127.0.0.1:%d%s" % (port, path), timeout=10)
    except urllib.error.HTTPError as e:
        r = e
    with r:
        return r.status, json.loads(r.read())


def generator(folder):
    """-> (rc, stdout, stderr lines) of the generator's own command line."""
    p = subprocess.run(["node", "generate.mjs", str(folder)], cwd=ROOT / "xstate", capture_output=True, text=True, timeout=120)
    return p.returncode, p.stdout, p.stderr.split("\n")


def files_say(folder):
    out = {}
    for f in sorted(Path(folder).glob("*.json")):
        if f.name != "schema.json":
            b = json.loads(f.read_text(encoding="utf-8"))
            out[b["gate"]] = b["stage_to"]
    return out


class StrictGateFilesWords(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.db = os.path.join(cls.dir, "new.db")
        populate(cls.db).close()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def copy(self, change=None):
        d = Path(tempfile.mkdtemp(dir=self.dir))
        for f in rulesets.RULESETS.glob("*.json"):
            shutil.copy(f, d / f.name)
        if change:
            change(d)
        return d

    def readapi_serves(self, d):
        """-> (srv.refused, status, body) of /api/gates; any exception out of load_reached or make_server fails the test (readapi must not crash)."""
        try:
            readapi.load_reached(d)
            srv = readapi.make_server(self.db, 0, rulesets=d)
        except Exception as e:  # noqa: BLE001
            self.fail("readapi raised instead of answering: %s: %s" % (type(e).__name__, e))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            st, body = _get(srv.server_address[1], "/api/gates")
        finally:
            srv.shutdown()
            srv.server_close()
        return srv.refused, st, body

    def check_refused(self, change, why):
        d = self.copy(change)
        L = WORDS % why
        refused, st, body = self.readapi_serves(d)
        rc, _, err = generator(d)
        print("\n  readapi:   %s %r\n  generator: rc %d %r" % (st, refused, rc, err[:2]), file=sys.stderr)
        self.assertEqual(refused, L, "readapi: the refusal line is not the per-cause line")
        self.assertEqual((st, body), (503, {"ok": False, "error": L}), "readapi: /api/gates is not 503 with the per-cause line")
        self.assertNotEqual(rc, 0, "the generator accepted (rc 0)")
        self.assertIn(L, err, "the generator does not print the per-cause line, byte for byte")

    def check_accepted(self, change, moved):
        d = self.copy(change)
        refused, st, body = self.readapi_serves(d)
        rc, out, err = generator(d)
        self.assertIsNone(refused)
        self.assertEqual(rc, 0, err[:3])
        gen = {g: v["reached"] for g, v in json.loads(out)["gates"].items()}
        self.assertEqual((st, body["reached"]), (200, gen), "both accept, with the same map")
        self.assertEqual(gen, files_say(d), "the map is what the files say")
        for g, v in moved.items():
            self.assertEqual(gen[g], v)


def _bad(change, why):
    return lambda self: self.check_refused(change, why)


def _good(change, moved):
    return lambda self: self.check_accepted(change, moved)


for _name, _basis, _change, _why in CASES:
    setattr(StrictGateFilesWords, "test_%s_%s_both_refuse_the_same_words" % (_basis, _name), _bad(_change, _why))
for _name, _change, _moved in GOOD:
    setattr(StrictGateFilesWords, "test_good_%s_both_accept_the_same_map" % _name, _good(_change, _moved))


class LimitRows(unittest.TestCase):
    """The LIMIT rows (docstring): readapi's words are the gate and are asserted; the generator's words are recorded and asserted. Takes the helpers of StrictGateFilesWords, none of its tests."""

    setUpClass, tearDownClass = StrictGateFilesWords.__dict__["setUpClass"], StrictGateFilesWords.__dict__["tearDownClass"]
    copy, readapi_serves = StrictGateFilesWords.copy, StrictGateFilesWords.readapi_serves

    def check_limit(self, change, py_why, js_why):
        d = self.copy(change)
        L, LJ = WORDS % py_why, WORDS % js_why
        refused, st, body = self.readapi_serves(d)
        rc, _, err = generator(d)
        self.assertEqual(refused, L, "readapi (the gate): not its words")
        self.assertEqual((st, body), (503, {"ok": False, "error": L}))
        self.assertNotEqual(rc, 0, "the generator accepted (rc 0)")
        self.assertIn(LJ, err, "the generator's recorded words changed")
        self.assertNotEqual(L, LJ, "no LIMIT any more: the two readers agree, move this row to CASES")


def _limit(change, py_why, js_why):
    return lambda self: self.check_limit(change, py_why, js_why)


for _name, _change, _py, _js in LIMITS:
    setattr(LimitRows, "test_limit_%s_readapi_gate_generator_recorded" % _name, _limit(_change, _py, _js))


if __name__ == "__main__":
    unittest.main()
