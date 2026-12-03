#!/usr/bin/env python3
"""qa_junit.py: run the NAMED tests of a ticket and write junit.xml (stdlib only; N3c).
  qa_junit.py --named FILE --head SHA40 --ref REF --out FILE [--ticket N] [--tests-dir tests]     run in <clone>/engine with PYTHONPATH=.
FILE holds one `tests/<module>.py::<name>` per line (the form of engine/bifrost/qa_named.ID). A name matches the method name EXACTLY; a named test the loader does not find gets
NO testcase (the reader sees it missing, never a pass); an import error of a module is one <error> testcase named `<module>.import`.
Exit 0 = the file was written (failed named tests are in the xml), 2 = NOT CHECKED or REFUSED (nothing written). The named file is hostile input."""
import argparse
import contextlib
import io
import os
import re
import stat
import sys
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET

ID = re.compile(r"(?:engine/)?tests/(test_[A-Za-z0-9_]+)\.py::(?:[A-Za-z_][A-Za-z0-9_]*::)?(test[A-Za-z0-9_]*)\Z")
BAD_XML = re.compile("[^\x09\x0a\x0d\x20-퟿-�\U00010000-\U0010ffff]")
MAX_BYTES, MAX_IDS, CUT = 1048576, 200, 2000


class NotChecked(Exception):
    pass


def clean(text):
    return BAD_XML.sub("", str(text))[:CUT]


def read_named(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        raise NotChecked("named file is not a regular file")
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise NotChecked("named file is not a regular file")
    with os.fdopen(fd, "rb") as fh:
        st = os.fstat(fh.fileno())
        if st.st_size > MAX_BYTES:
            raise NotChecked("named file is over %d bytes" % MAX_BYTES)
        raw = fh.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise NotChecked("named file is over %d bytes" % MAX_BYTES)
    try:
        lines = raw.decode("utf-8").splitlines()
    except UnicodeDecodeError:
        raise NotChecked("named file is not UTF-8")
    ids = [l.strip() for l in lines if l.strip()]
    for i in ids:
        if not ID.match(i):
            raise NotChecked("bad test id: " + i[:80])
    if len(ids) > MAX_IDS:
        raise NotChecked("more than %d named tests" % MAX_IDS)
    if not ids:
        raise NotChecked("no named test")
    out = []
    for i in ids:
        m = ID.match(i)
        if (m.group(1), m.group(2)) not in out:
            out.append((m.group(1), m.group(2)))
    return out


def flatten(suite):
    for t in suite:
        if isinstance(t, unittest.TestSuite):
            yield from flatten(t)
        else:
            yield t


class Result(unittest.TestResult):
    def __init__(self):
        super().__init__()
        self.kind, self.text = None, ""

    def _set(self, kind, text):
        if self.kind is None:
            self.kind, self.text = kind, text

    def addFailure(self, test, err):
        self._set("failure", self._exc_info_to_string(err, test))

    def addError(self, test, err):
        self._set("error", self._exc_info_to_string(err, test))

    def addSkip(self, test, reason):
        self._set("skipped", reason)

    def addUnexpectedSuccess(self, test):
        self._set("failure", "unexpected success")

    def addSubTest(self, test, subtest, err):
        if err is not None:
            self._set("failure" if issubclass(err[0], test.failureException) else "error", self._exc_info_to_string(err, test))


def case(parent, classname, name, secs, kind=None, text=""):
    c = ET.SubElement(parent, "testcase", classname=classname, name=name, time="%.3f" % secs)
    if kind:
        t = clean(text)
        e = ET.SubElement(c, kind, message=(t.strip().splitlines() or [""])[-1][:300] if kind != "skipped" else t)
        e.text = t
    return c


def build(named, head, ref, ticket, tests_dir):
    root = ET.Element("testsuites")
    n = {"tests": 0, "failures": 0, "errors": 0, "skipped": 0}
    modules = []
    for mod, _ in named:
        if mod not in modules:
            modules.append(mod)
    for mod in modules:
        suite = ET.SubElement(root, "testsuite", name=mod)
        try:
            loaded = list(flatten(unittest.defaultTestLoader.discover(tests_dir, pattern=mod + ".py", top_level_dir=tests_dir)))
        except Exception as e:                                                            # a tests dir that cannot be walked: nothing found, nothing claimed
            loaded = []
        want = {nm for m, nm in named if m == mod}
        for t in loaded:
            if type(t).__name__ == "_FailedTest":
                case(suite, mod, mod + ".import", 0.0, "error", getattr(t, "_exception", "") and str(t._exception))
                n["tests"] += 1
                n["errors"] += 1
                continue
            if getattr(t, "_testMethodName", None) not in want:
                continue
            res = Result()
            t0 = time.time()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                t.run(res)
            kind = res.kind
            cls = t.__class__
            case(suite, "%s.%s" % (cls.__module__, cls.__qualname__), t._testMethodName, time.time() - t0, kind, res.text)
            n["tests"] += 1
            if kind:
                n[{"failure": "failures", "error": "errors", "skipped": "skipped"}[kind]] += 1
    root.set("head", head)
    root.set("ref", ref)
    if ticket:
        root.set("ticket", ticket)
    for k in ("tests", "failures", "errors", "skipped"):
        root.set(k, str(n[k]))
    root.set("named", str(len(named)))
    return root, n["tests"]


def write_atomic(path, root):
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        st = None
    if st is not None and not stat.S_ISREG(st.st_mode):
        raise PermissionError(path)
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(path)), prefix=os.path.basename(path) + ".")
        with os.fdopen(fd, "wb") as fh:
            os.fchmod(fh.fileno(), 0o644)
            ET.ElementTree(root).write(fh, encoding="utf-8", xml_declaration=True)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
        tmp = None
    finally:
        if tmp:
            with contextlib.suppress(OSError):
                os.unlink(tmp)


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise NotChecked(message)


def run(argv):
    p = Parser(add_help=False)
    for f in ("named", "head", "ref", "out", "ticket", "tests-dir"):
        p.add_argument("--" + f)
    a = p.parse_args(argv)
    for f in ("named", "head", "ref", "out"):
        if getattr(a, f) is None:
            raise NotChecked("missing flag --" + f)
    if not re.fullmatch(r"[0-9a-f]{40}", a.head):
        raise NotChecked("bad --head")
    if not re.fullmatch(r"[0-9]+|local", a.ref):
        raise NotChecked("bad --ref")
    if a.ticket is not None and not re.fullmatch(r"[0-9]+", a.ticket):
        raise NotChecked("bad --ticket")
    named = read_named(a.named)
    try:
        st = os.lstat(a.out)
        if not stat.S_ISREG(st.st_mode):
            print("REFUSED: --out %s exists and is not a regular file" % a.out)
            return 2
    except FileNotFoundError:
        pass
    root, count = build(named, a.head, a.ref, a.ticket, a.tests_dir or "tests")
    write_atomic(a.out, root)
    print("qa_junit ref=%s head=%s named=%d testcases=%d written=%s" % (a.ref, a.head[:8], len(named), count, a.out))
    return 0


def main(argv=None):
    try:
        return run(sys.argv[1:] if argv is None else argv)
    except NotChecked as e:
        print("NOT CHECKED: qa_junit: %s" % e)
        return 2
    except Exception as e:
        print("NOT CHECKED: qa_junit crashed (%s), nothing written" % type(e).__name__)
        return 2


if __name__ == "__main__":
    sys.exit(main())
