"""Row NEW-N15b: docs/first-build-read-record.md lists the 13 merged first-build PRs
and this test keeps the list honest. No network, no gh."""
import os
import re
import stat
import tempfile
import unittest
import unicodedata

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DOC = os.path.join(ROOT, "docs", "first-build-read-record.md")
MAX_BYTES = 1024 * 1024
RELAYS = {"dume", "insyncalan"}

# The Facts text of the row (read on main c92ea03f, 03-12-2026), not GitHub.
FACTS = {
    526: "7f99b145ee8b64e760bff3270650a6944cca2c32",
    531: "d6375a5b6344d8154a6c8c225c82140fc0c813c0",
    533: "d03f1dcf52340cbcfd83113970d2c889a71bcee4",
    534: "f58d9f32827911afd4c3feb569319b39c6bff8ab",
    535: "1fcbc54677763e91c85e935f9bac1260a482df18",
    541: "54ecb4070eec1bbab56a3e9a9e3b49e7f842f5e1",
    542: "24f88bfc2f34a4ae90db0281a91aec36554115b0",
    544: "03195ba5dfdaa7ed1ccc00311219d127b08e1e3b",
    545: "ce24010bcb094247d83fb44f4bbe239e3bf1fee9",
    546: "63cff0b8b681a6def3dfc4df7247ac4a7f05d0d0",
    547: "2ccbd48552ea4dc0de0deaab543f8c0f38ed1717",
    549: "c5bfd3b5a325aa5b500ae8bee7a088e3cb4f1a27",
    587: "2ff1b3c6718f2bfd8d0c5285d6ca269bad70c73b",
}

READ_RE = re.compile(r"^READ (\S+) (\S+)$")
WAIVED_RE = re.compile(r"^WAIVED (\S+) (.*)$")
HEAD_RE = re.compile(r"^[0-9a-f]{40}$")
STILL_RE = re.compile(r"^Still without a READ: (.*)$", re.M)


def _read_text(path):
    """Read one regular file; ValueError with one reason for anything else."""
    try:
        st = os.lstat(path)
    except OSError:
        raise ValueError("NOT CHECKED: file missing")
    if stat.S_ISLNK(st.st_mode):
        raise ValueError("NOT CHECKED: file is a symlink")
    if not stat.S_ISREG(st.st_mode):
        raise ValueError("NOT CHECKED: not a regular file")
    if st.st_size > MAX_BYTES:
        raise ValueError("NOT CHECKED: file too large")
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        raise ValueError("NOT CHECKED: file cannot be opened")
    try:
        with os.fdopen(fd, "rb") as fh:
            data = fh.read(MAX_BYTES + 1)
    except OSError:
        raise ValueError("NOT CHECKED: file cannot be read")
    if len(data) > MAX_BYTES:
        raise ValueError("NOT CHECKED: file too large")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError("NOT CHECKED: file is not UTF-8")


def parse_record(path):
    """Return (rows, still_line); rows is a list of (pr, head, merged, status)."""
    text = _read_text(path)
    rows = []
    for line in text.splitlines():
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) != 4:
            raise ValueError("NOT CHECKED: table row without 4 cells")
        if cells[0] == "PR" or set(cells[0]) <= set("-: "):
            continue
        if any(c[:1] in "{[" for c in cells):
            raise ValueError("NOT CHECKED: nested json cell")
        m = re.fullmatch(r"#(\d+)", cells[0])
        if not m:
            raise ValueError("NOT CHECKED: bad PR cell")
        if not HEAD_RE.match(cells[1]):
            raise ValueError("NOT CHECKED: head is not 40 hex")
        rows.append((int(m.group(1)), cells[1], cells[2], cells[3]))
    prs = [r[0] for r in rows]
    if len(set(prs)) != len(prs):
        raise ValueError("NOT CHECKED: duplicated PR")
    found = STILL_RE.findall(text)
    if len(found) != 1:
        raise ValueError("NOT CHECKED: need exactly one Still without a READ line")
    return rows, found[0].strip()


def _name_ok(name):
    n = unicodedata.normalize("NFKC", name)
    n = "".join(ch for ch in n if unicodedata.category(ch) != "Cf")
    return n.casefold() not in RELAYS and n != ""


def status_problem(pr, status):
    """None when the cell is one of the three forms, else the reason."""
    if status == "NO READ":
        return None
    m = READ_RE.match(status)
    if m:
        if not _name_ok(m.group(1)):
            return "reader is a relay login"
        want = r"https://github\.com/insyncalan/bifrost-2\.0/pull/%d#issuecomment-\d+" % pr
        if not re.fullmatch(want, m.group(2)):
            return "url is not this PR's own comment"
        return None
    m = WAIVED_RE.match(status)
    if m:
        if not re.fullmatch(r"WO-M\d+", m.group(1)):
            return "waiver needs a WO id"
        if not m.group(2).strip():
            return "waiver needs a reason"
        return None
    return "other text"


def still_line(rows):
    prs = sorted(r[0] for r in rows if r[3] == "NO READ")
    return " ".join("#%d" % p for p in prs) if prs else "none"


class Doc(unittest.TestCase):
    def setUp(self):
        self.rows, self.still = parse_record(DOC)

    def test_table_has_the_13_prs_with_full_heads(self):
        self.assertEqual(len(self.rows), 13)
        self.assertEqual({r[0]: r[1] for r in self.rows}, FACTS)
        for r in self.rows:
            self.assertTrue(r[2].strip())

    def test_status_cell_has_one_of_three_forms(self):
        for r in self.rows:
            self.assertIsNone(status_problem(r[0], r[3]), r)
        for bad in ("", "no read", "READ", "OK", "READ x", "WAIVED", "done"):
            self.assertIsNotNone(status_problem(526, bad), bad)

    def test_read_cell_needs_a_person_and_the_prs_own_comment_url(self):
        url = "https://github.com/insyncalan/bifrost-2.0/pull/526#issuecomment-123"
        self.assertIsNone(status_problem(526, "READ alice " + url))
        self.assertIsNotNone(status_problem(531, "READ alice " + url))
        for who in ("dume", "DUME", "InSyncAlan", "ｄume", "du​me", "ins​yncalan"):
            self.assertIsNotNone(status_problem(526, "READ %s %s" % (who, url)), who)
        for u in ("https://github.com/insyncalan/bifrost-2.0/pull/526",
                  "https://github.com/insyncalan/bifrost-2.0/pull/5260#issuecomment-1",
                  "https://example.com/insyncalan/bifrost-2.0/pull/526#issuecomment-1",
                  "https://github.com/insyncalan/bifrost-2.0/pull/526#issuecomment-x"):
            self.assertIsNotNone(status_problem(526, "READ alice " + u), u)

    def test_waiver_needs_a_wo_id(self):
        self.assertIsNone(status_problem(526, "WAIVED WO-M12 owner accepts the risk"))
        for bad in ("WAIVED Alice owner accepts", "WAIVED WO-M owner", "WAIVED WO-12 x",
                    "WAIVED WO-M12 ", "WAIVED  "):
            self.assertIsNotNone(status_problem(526, bad), bad)

    def test_still_without_a_read_line_equals_the_table(self):
        self.assertEqual(self.still, still_line(self.rows))
        self.assertEqual(still_line([(1, "", "", "NO READ"), (2, "", "", "READ a u")]), "#1")
        self.assertEqual(still_line([(2, "", "", "READ a u")]), "none")
        self.assertEqual(still_line([(9, "", "", "NO READ"), (3, "", "", "NO READ")]), "#3 #9")

    def test_first_state_is_13_no_read(self):
        self.assertEqual([r[3] for r in self.rows], ["NO READ"] * 13)
        self.assertEqual(self.still, " ".join("#%d" % p for p in sorted(FACTS)))

    def test_no_network_is_used(self):
        src = open(__file__, encoding="utf-8").read()
        for word in ("socket", "urllib", "requests", "subprocess", "http.client"):
            self.assertNotIn("import " + word, src)


class Parser(unittest.TestCase):
    def _good(self):
        head = "a" * 40
        return ("| PR | merged head | merged | status |\n|---|---|---|---|\n"
                "| #1 | %s | 29-11 | NO READ |\n\nStill without a READ: #1\n" % head)

    def test_bad_files_are_not_checked_not_a_traceback(self):
        with tempfile.TemporaryDirectory() as d:
            good = os.path.join(d, "good.md")
            with open(good, "w") as fh:
                fh.write(self._good())
            self.assertEqual(parse_record(good)[1], "#1")

            def raises(path):
                with self.assertRaises(ValueError) as cm:
                    parse_record(path)
                self.assertTrue(str(cm.exception).startswith("NOT CHECKED"))

            raises(os.path.join(d, "missing.md"))
            link = os.path.join(d, "link.md")
            os.symlink(good, link)
            raises(link)
            raises(d)
            fifo = os.path.join(d, "fifo.md")
            os.mkfifo(fifo)
            raises(fifo)
            big = os.path.join(d, "big.md")
            with open(big, "wb") as fh:
                fh.truncate(70 * 1024 * 1024)
            raises(big)
            for name, body in (
                ("utf.md", None),
                ("dup.md", self._good().replace("\n\n", "\n| #1 | %s | 29-11 | NO READ |\n\n" % ("a" * 40))),
                ("short.md", self._good().replace("a" * 40, "a" * 39)),
                ("json.md", self._good().replace("29-11", '{"a": 1}')),
                ("noline.md", self._good().replace("Still without", "Other")),
            ):
                p = os.path.join(d, name)
                with open(p, "wb") as fh:
                    fh.write(b"\xff\xfe\x00" if body is None else body.encode())
                raises(p)


if __name__ == "__main__":
    unittest.main()
