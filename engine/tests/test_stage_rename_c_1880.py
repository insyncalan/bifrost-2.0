"""Row 1880 (stage rename, class C): merge commit 460454e8 (bifrost #624) changed ONLY comments, on 4 lines of 3 files. The CI clone has no history, so the 4 lines before and after are kept below as data
(taken from that commit) and checked against the files of this tree: the code part of each pair is the same before and after, only the comment differs, and each file still holds that code line."""
import ast
import io
import tokenize
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FILES = ("engine/bifrost/intake_check.py", "engine/bifrost/kv_ledger.py", "engine/bifrost/seed_stage.py")

PAIRS = (      # (file, line before, line after) of merge commit 460454e8: the 4 changed lines, kept here because the CI clone has no history
    ("engine/bifrost/intake_check.py",
     "               \"0 Ticket review\": 0, **{n: 1 for n in seed_stage.READY_NAMES}, **seed_stage.DIRECT}      # the old board names of seed_stage (6 Merge ready -> 4, 7 Merged -> 5, 8 Released -> 6)",
     "               \"0 Ticket review\": 0, **{n: 1 for n in seed_stage.READY_NAMES}, **seed_stage.DIRECT}      # the old board names of seed_stage, read on purpose: an item may still carry one (6 Merge ready -> 4, 7 Merged -> 5, 8 Released -> 6)"),
    ("engine/bifrost/kv_ledger.py",
     "STAGE_NAMES_KV = {0: \"Ticket review\", 1: \"Not started\", 2: \"Building\", 3: \"PR open\", 4: \"In reads\", 5: \"Reads passed\", 6: \"Merge ready\", 7: \"Merged\", 8: \"Released\"}",
     "STAGE_NAMES_KV = {0: \"Ticket review\", 1: \"Not started\", 2: \"Building\", 3: \"PR open\", 4: \"In reads\", 5: \"Reads passed\", 6: \"Merge ready\", 7: \"Merged\", 8: \"Released\"}      # the old board names, read on purpose: the KV ledger still stores the old stage numbers 0..8 (Merged 7, Released 8) while the engine numbers are 5 and 6; this table names the KV numbers; moving the KV numbers is a separate design row, not built"),
    ("engine/bifrost/seed_stage.py",
     "READY_NAMES = (\"1 Not started\", \"1 Ready for Build\")      # the old board name and the live one (rules/transitions.json); both need the same proof",
     "READY_NAMES = (\"1 Not started\", \"1 Ready for Build\")      # the old board name and the live one (rules/transitions.json); both need the same proof; the old board name is read on purpose (a board item may still carry it)"),
    ("engine/bifrost/seed_stage.py",
     "DIRECT = {\"6 Merge ready\": 4, \"7 Merged\": 5, \"8 Released\": 6,      # the old board names",
     "DIRECT = {\"6 Merge ready\": 4, \"7 Merged\": 5, \"8 Released\": 6,      # the old board names, read on purpose: an item may still carry one, so each maps to its engine stage next to the live names"),
)


def code_part(line):
    return line.split("#", 1)[0].rstrip()


def code_tokens(text):
    """every token but comments and layout, as (type name, text): a string literal, a number or a key shows up here"""
    layout = {tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT, tokenize.ENDMARKER}
    toks = []
    try:
        for t in tokenize.generate_tokens(io.StringIO(text + "\n").readline):
            if t.type not in layout:
                toks.append((tokenize.tok_name[t.type], t.string))
    except tokenize.TokenError:          # a line that opens a bracket the next line closes: the tokens up to the end of the line are all there is
        pass
    return toks


def comment_of(line):
    return line.split("#", 1)[1] if "#" in line else ""


class StageRenameC(unittest.TestCase):
    def test_ast_is_identical_before_and_after(self):
        # the file as it was before = this tree's file with each line whose code part is a pair's code part put back to the "before" line: its AST must equal the AST of the file as it is
        for path in FILES:
            now = (ROOT / path).read_text()
            before = now.splitlines()
            hit = 0
            for p, old, new in PAIRS:
                if p != path:
                    continue
                at = [i for i, l in enumerate(before) if code_part(l) == code_part(new)]
                self.assertEqual(len(at), 1, "%s: the code line of the pair is not in the file exactly once: %s" % (path, code_part(new)[:60]))
                before[at[0]] = old
                hit += 1
            self.assertGreaterEqual(hit, 1, path)
            self.assertEqual(ast.dump(ast.parse("\n".join(before) + "\n")), ast.dump(ast.parse(now)), path)

    def test_no_literal_key_or_number_changes(self):
        self.assertEqual(len(PAIRS), 4)                                       # the 4 lines of the commit
        self.assertEqual(sorted({p for p, _, _ in PAIRS}), sorted(FILES))     # in the 3 files
        for path, old, new in PAIRS:
            self.assertNotEqual(old, new, path)
            self.assertEqual(code_part(old), code_part(new), path)            # the code part of the line is the same string
            self.assertEqual(code_tokens(old), code_tokens(new), path)        # so every name, string, key and number is the same, in the same order
            self.assertTrue(comment_of(new).strip(), path)                    # the line after carries a comment


if __name__ == "__main__":
    unittest.main()
