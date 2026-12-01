"""Row 1884: the pure port of the tower points hash, pinned to vectors copied from the tower function. Fakes only."""
import importlib.util
import os
import random
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from bifrost import points_hash as ph  # noqa: E402
from test_ready_fix_live import BROKEN  # noqa: E402

# bodies and hashes copied from running ~/wo/gates/ticket_lint.py points_hash on 01-12 (the tower function itself is compared too when the file is on the box)
VECTORS = {
    'table': ('# T\n\n## Numbered points\n\n| # | What must be true | Exact value | Widths | Themes | Source | Test |\n|---|---|---|---|---|---|---|\n| AP1 | a  thing | 5 | no layout | no layout | x | t::a |\n| AP2 | b \\| c | 6 | | | y | t::b |\n\n## Words\n\nnone   here\n\n## Definition of done\n\nDoD-1 | AP1 | t::a\n\n## Five items\nSize: S\n', 'd59690f5c9f4665ac8467d870a3834045547492a'),
    'line': ('## Numbered points\nAP1 | what | value | widths | themes | source\nAP2: free text | v\n\n## Words\n\nw1\n\n## Review\nREVIEW APPROVE x v12345678\n', 'ab88276dc12355738c8a6a4ced65ba841d38cd42'),
    'nodod': ('## Acceptance points\nAP1 | a | b\n\n## WORDS\nz\n', 'bc31123933a69b79b04e1d39339f4f7187db6017'),
    'empty': ('plain body\n', '331531af712f321f8f9585b6c4c96cb8ed44cd7d'),
    'crlf': ('# T\r\n\r\n## Numbered points\r\n\r\n| # | What must be true | Exact value | Widths | Themes | Source | Test |\r\n|---|---|---|---|---|---|---|\r\n| AP1 | a  thing | 5 | no layout | no layout | x | t::a |\r\n| AP2 | b \\| c | 6 | | | y | t::b |\r\n\r\n## Words\r\n\r\nnone   here\r\n\r\n## Definition of done\r\n\r\nDoD-1 | AP1 | t::a\r\n\r\n## Five items\r\nSize: S\r\n', 'd59690f5c9f4665ac8467d870a3834045547492a'),
    'bare0': ('2) Numbered points:\n| AP2 | c | d |\n3. Words\nAP3: free | x\nDEFINITION OF DONE\n**bold** text   spaces\n', '87e07298d395648fbf074ef4270f417e923ea5fd'),
    'bare1': ('2. Numbered points\n- bullet\n| AP2 | c | d |\n2) another\n| AP2 | c | d |\n## Words\nAP1 | a | b\n| AP2 | c | d |\n2) another\nAP1 | a | b\n## Definition of done\nAP1 | a | b\n2) another\nAP1 | a | b\n**bold** text   spaces\n', '480eda682e991199d5233d7c8ceb1f8cdacef05a'),
    'bare2': ('2. Numbered points\n**bold** text   spaces\n| AP2 | c | d |\nWORDS\n**bold** text   spaces\n1. a bare numbered line\n| AP2 | c | d |\nDEFINITION OF DONE\nAP3: free | x\n| AP2 | c | d |\n', '2d426d69470c94dded9328b278f3e6226210ebe6'),
    'bare3': ('NUMBERED POINTS\n2) another\n## Words\n**bold** text   spaces\n- bullet\nAP3: free | x\n\n5. Definition of done\nAP3: free | x\n  3. indented numbered\n2) another\n1. a bare numbered line\n', '1b319d6e662403f240e8342d047e4cfa5f108382'),
    'bare4': ('Numbered points\n**bold** text   spaces\n\nAP3: free | x\n3. Words\n  3. indented numbered\n| AP2 | c | d |\n| AP2 | c | d |\n**bold** text   spaces\n## Definition of done\n1. a bare numbered line\nAP3: free | x\n1. a bare numbered line\n\n', '3d8e8386b268d1be159e834ebb4bce745f41cf35'),
    'bare5': ('**Numbered points**\n**bold** text   spaces\n## Words\nAP3: free | x\nAP3: free | x\n\n5. Definition of done\n| AP2 | c | d |\n| AP2 | c | d |\n  3. indented numbered\n\n', '61a3ff5b35aa627354c41807d17967d2bf6a8216'),
    'bare6': ('Numbered points\n\n  3. indented numbered\n- bullet\n## Words\nAP1 | a | b\n\nAP3: free | x\n## Definition of done\n| AP2 | c | d |\n\n', 'cb88d45314952be3ab64db418f28825a31b5422d'),
    'bare7': ('## Numbered points\n2) another\n- bullet\n3. Words\n\n| AP2 | c | d |\n1. a bare numbered line\n\nDEFINITION OF DONE\n**bold** text   spaces\n  3. indented numbered\n1. a bare numbered line\n- bullet\n', '3133f458c1c7a4fe2b63932e191a68a2ea87b0e7'),
}

BASE = BROKEN.replace("**Five items**", "## Numbered points\n| AP1 | a | b |\n\n**Five items**")      # the five-item block sits under the points section: repairing it moves the tower points hash
H0 = ph.points_hash(BASE)
HUMAN = BASE + "\n## Review\nREVIEW APPROVE some-person v%s\n" % H0


class Hash(unittest.TestCase):
    def test_points_hash_matches_the_tower_function(self):
        for k, (body, want) in VECTORS.items():
            self.assertEqual(ph.points_hash(body), want, k)
        path = os.environ.get("BIFROST_WO", os.path.expanduser("~/wo")) + "/gates/ticket_lint.py"
        if os.path.isfile(path):
            spec = importlib.util.spec_from_file_location("tower_ticket_lint", path)
            tl = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(tl)
            for k, (body, want) in list(VECTORS.items()) + [("five", (HUMAN, None))]:
                self.assertEqual(ph.points_hash(body), tl.points_hash(tl.split_sections(body)[0]), k)
            rnd = random.Random(3)      # bare numbered lines, numbered / upper-case / bold headings, CRLF: the same hash as the tower for 300 bodies
            heads = ["## Numbered points", "2. Numbered points", "2) Numbered points:", "**Numbered points**", "NUMBERED POINTS", "## Words", "3. Words", "WORDS", "## Definition of done", "5. Definition of done"]
            pool = ["AP1 | a | b", "| AP2 | c | d |", "1. a bare numbered line", "2) another", "  3. indented", "AP3: free | x", "- bullet", "", "**bold** text   spaces"]
            for n in range(300):
                body = "\n".join(sum(([rnd.choice(heads)] + [rnd.choice(pool) for _ in range(rnd.randint(0, 4))] for _ in range(rnd.randint(1, 4))), []))
                body = body.replace("\n", "\r\n") if n % 3 == 0 else body
                self.assertEqual(ph.points_hash(body), tl.points_hash(tl.split_sections(body)[0]), repr(body))


if __name__ == "__main__":
    unittest.main()
