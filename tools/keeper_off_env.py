"""P6 (row 1825): the REAL env for tools/keeper_off.py, steps A to I. Steps A to D are READ-ONLY except step B's one save (file + md5) under the state folder.
Steps E to I run only with `--go "<Alan's word>"` (allow_apply=True); every one of them goes through the same runner/fs/crontab_writer, so tests use fakes. move_test_ticket runs engine/bifrost/back_move.py through the runner on a hand-made test ticket (--test-ticket); stop_board_writes comments out the legacy board-writer cron lines (default pattern BOARD_PATTERN, saved first with an md5); retire_invariants needs a hand marker file.
The RECORD is a file under the state folder, `<record_name>.jsonl`, one JSON line {"step","result"} appended (flushed, fsynced) as each step result is saved; the last line of a step wins. A line that cannot be read raises RecordUnreadable: the run stops, never ok.
Every subprocess and file call goes through two injected objects so tests use fakes (no crontab, no network, no disk):
  runner(argv, cwd=None) -> (exit_code, stdout_text)     real: subprocess.run, no shell
  fs: exists(path), read(path), write_new(path, text)   real: RealFs(state_dir); write_new refuses an existing file and any path outside the state folder
A runner/fs error (non-zero exit where one is required, missing file) raises: keeper_off.run_step records it "not_checked", never ok.
Step I (rollback) only puts back lines an earlier stop saved: stop the new board writer by hand first; this tool stops no writer."""
import datetime
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import time

FEED_LOGS = {"clark-plan": "~/bifrost-shadow-v2/logs/feed.out", "clark": "~/bifrost-shadow-v2/logs/feed-clark.out"}  # from the runbook, step C


def real_runner(argv, cwd=None):
    p = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=120, check=False)
    return p.returncode, p.stdout


def real_crontab_writer(text):
    p = subprocess.run(["crontab", "-"], input=text, capture_output=True, text=True, timeout=60, check=False)
    return p.returncode


MAX_READ = 8 * 1024 * 1024


def safe_read_text(path, limit=MAX_READ):
    """Read one regular file as UTF-8 text: opened O_NONBLOCK|O_NOFOLLOW (a FIFO or a symlink never blocks or is followed), fstat must say regular file, more than `limit` bytes is refused.
    Raises OSError or ValueError with a one-line reason; never reads a path that is not a regular file."""
    path = os.path.expanduser(str(path))
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0))
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise ValueError(f"{path} is not a regular file")
        if st.st_size > limit:
            raise ValueError(f"{path} is {st.st_size} bytes, more than {limit} are refused")
        with os.fdopen(fd, "rb", closefd=False) as f:
            data = f.read(limit + 1)
    finally:
        os.close(fd)
    if len(data) > limit:
        raise ValueError(f"{path} is more than {limit} bytes: refused")
    return data.decode("utf-8")



BLOCKER_FUNCTIONS = {   # row 1825: the function each step A blocker is known by (plan-v2.0 W9-4a, b, c, i)
    "W9-4a": ("engine/tower/daily_cut.py", "main_runs"),
    "W9-4b": ("engine/bifrost/poller.py", "poll_once"),
    "W9-4c": ("engine/bifrost/collector.py", "_issue"),
    "W9-4i": ("engine/bifrost/board_writer.py", "send_pending"),
}

class ObserveFs:
    """Read-only fs for `keeper_off.py --observe`: reads go through safe_read_text, every write raises."""

    def __init__(self, state_dir):
        self.root = os.path.realpath(os.path.expanduser(state_dir))

    def exists(self, path):
        return os.path.exists(os.path.expanduser(path))

    def read(self, path):
        return safe_read_text(path)

    def _no(self, *a, **kw):
        raise PermissionError("--observe is read only: no write")

    write_new = replace = append = rename = _no


def no_crontab_writer(text):
    raise PermissionError("--observe is read only: no crontab write")


class RecordUnreadable(RuntimeError):
    pass

BOARD_PATTERN = r'board_autofix\.py|board_cleanup\.py|ledger\.py publish'
STAGE_SNIPPET = "import sys;from bifrost import db, ledger;c=db.connect(sys.argv[1]);s=ledger.load_state(c,sys.argv[2]);print(s['state'] if s else 'none')"

import hashlib


def _md5(t):
    return hashlib.md5(t.encode()).hexdigest()


KV_KEYS = ("_keeper_reads", "_keeper_prs", "_keeper_meta")
KV_NOT_REMOVED = "KV keys saved, not removed: a real KV delete waits for Alan's word at cutover"


def real_kv_reader(key):
    """The live KV value of a key as JSON text, None when the key is missing (kv_ledger.open_live; tower python; read only; NOT run by the tests)."""
    from bifrost import kv_ledger
    kvl = kv_ledger.open_live("keeper-retire")
    try:
        got = kvl.get(key)
    finally:
        kvl.close()
    return None if got is None else json.dumps(got[0], sort_keys=True)


def real_kv_stage(ticket):
    """The engine stage of a ticket in the live KV (kv_ledger.engine_view over the stored row), None when missing or outside the rules (tower python; read only; NOT run by the tests)."""
    from bifrost import kv_ledger
    kvl = kv_ledger.open_live("keeper-off-h")
    try:
        got = kvl.get(ticket)
    finally:
        kvl.close()
    try:
        return kv_ledger.engine_view(got[0])[0] if got else None
    except kv_ledger.NotChecked:      # an old-numbered row (row 1878 step 6b): no stage is read; the caller says "not read from the KV as a number"
        return None


class RealFs:
    def __init__(self, state_dir):
        self.root = os.path.realpath(os.path.expanduser(state_dir))

    def _inside(self, path):
        p = os.path.realpath(os.path.expanduser(path))
        return p == self.root or p.startswith(self.root + os.sep)

    def exists(self, path):
        return os.path.exists(os.path.expanduser(path))

    def read(self, path):
        with open(os.path.expanduser(path)) as f:
            return f.read()

    def write_new(self, path, text):
        if not self._inside(path):
            raise PermissionError(f"{path} is outside the state folder {self.root}")
        with open(os.path.expanduser(path), "x") as f:  # "x": FileExistsError if it exists, never overwritten
            f.write(text)


    def rename(self, src, dst):
        """Rename inside the state folder only; never over an existing file."""
        if not (self._inside(src) and self._inside(dst)):
            raise PermissionError(f"{src} or {dst} is outside the state folder {self.root}")
        if os.path.exists(os.path.expanduser(dst)):
            raise FileExistsError(dst)
        os.rename(os.path.expanduser(src), os.path.expanduser(dst))

    def replace(self, path, text):
        """Atomic replace of an existing file (temp file in the same folder, then os.replace), inside the state folder only; the mode is kept."""
        if not self._inside(path):
            raise PermissionError(f"{path} is outside the state folder {self.root}")
        path = os.path.expanduser(path)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path) or ".", prefix=".tmp-keeper-off-")
        try:
            with os.fdopen(fd, "w") as f:
                f.write(text)
                f.flush()
                os.fsync(f.fileno())
            shutil.copymode(path, tmp)
            os.replace(tmp, path)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise

    def append(self, path, text):
        if not self._inside(path):
            raise PermissionError(f"{path} is outside the state folder {self.root}")
        with open(os.path.expanduser(path), "a") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())


class RealEnv:
    def __init__(self, state_dir, repo, engine_dir, runner=real_runner, fs=None, clock=None, feed_logs=None, allow_apply=False, record_name="keeper-off-record",
                 crontab_writer=real_crontab_writer, sleeper=time.sleep, mtime=None, verifier="~/wo/ledger_verify.py",
                 test_ticket=None, test_bodies=None, test_to=None, db="ledger.sqlite", ts=None, board_pattern=None, keeper_state=None, kv_reader=None, kv=False, kv_stage_reader=None):
        self.state_dir = os.path.expanduser(state_dir)
        self.repo, self.engine_dir, self.runner = repo, engine_dir, runner
        self.fs = fs if fs is not None else RealFs(state_dir)
        self.clock = clock or (lambda: datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=4))))
        self.feed_logs = feed_logs or FEED_LOGS
        self.allow_apply, self.crontab_writer, self.sleeper, self.verifier = allow_apply, crontab_writer, sleeper, verifier
        self.mtime = mtime or (lambda p: os.path.getmtime(os.path.expanduser(p)))
        self.test_ticket, self.test_bodies, self.test_to, self.db, self.ts = test_ticket, test_bodies, test_to, db, ts
        self.keeper_state, self.kv_reader = keeper_state, kv_reader or real_kv_reader
        self.kv, self.kv_stage_reader = kv, kv_stage_reader or real_kv_stage
        self.board_pattern = board_pattern or BOARD_PATTERN
        self.board_base = f"{self.state_dir}/board-cron-{ts}"
        self.record_path = f"{self.state_dir}/{record_name}.jsonl"
        self.inside_path = f"{self.state_dir}/dume-keeper-inside.json"

    def _run(self, argv, cwd=None):
        code, out = self.runner(argv, cwd=cwd)
        if code != 0:
            raise RuntimeError(f"{' '.join(argv)} exited {code}")
        return out

    def now(self):
        return self.clock().strftime("%d-%m %H:%M Dubai")

    def git_log(self):
        return self._run(["git", "log", "origin/main", "--oneline"], cwd=self.repo)

    def blocker_functions(self):
        """Row 1825: {blocker: True when its function is defined in the file on origin/main}, read with `git show origin/main:PATH`; a read that fails or a file without the function is False, never an error."""
        out = {}
        for tag, (path, name) in BLOCKER_FUNCTIONS.items():
            try:
                out[tag] = re.search(r"(?m)^\s*def " + re.escape(name) + r"\(", self._run(["git", "show", "origin/main:" + path], cwd=self.repo)) is not None
            except Exception:  # noqa: BLE001
                out[tag] = False
        return out

    def crontab(self):
        return self._run(["crontab", "-l"])

    def feed_last_line(self, which):
        path = self.feed_logs[which]
        lines = [ln for ln in self._run(["tail", "-n", "5", os.path.expanduser(path)]).splitlines() if ln.strip()]
        return lines[-1] if lines else ""

    def exists(self, path):
        return self.fs.exists(path)

    def read_file(self, path):
        return self.fs.read(path)

    def write_file(self, path, text):
        if path == self.inside_path and self.fs.exists(path):
            self.fs.replace(path, text)  # the one file step E changes: atomic replace, the old file was saved first
        else:
            self.fs.write_new(path, text)  # new files only, inside the state folder (step B's save + md5)

    def cutover(self, args):
        if "--add" in args or ("--apply" in args and not self.allow_apply):
            raise PermissionError("the cutover runs with --apply only under --go, and never with --add")
        code, out = self.runner(["python3", "-m", "bifrost.cutover"] + list(args), cwd=self.engine_dir)
        return code, out

    def cutover_kv(self, args):
        """Step D on the KV ledger: bifrost.cutover ... --kv, dry. Never --apply, --add or --db (the cutover refuses --kv with --db)."""
        if "--add" in args or "--db" in args or ("--apply" in args and not self.allow_apply):
            raise PermissionError("the --kv cutover runs with --apply only under --go, and never with --add or --db")
        if "--kv" not in args:
            raise PermissionError("cutover_kv needs --kv")
        return self.runner(["python3", "-m", "bifrost.cutover"] + list(args), cwd=self.engine_dir)

    def ps_keeper(self):
        return "\n".join(ln for ln in self._run(["ps", "-eo", "args"]).splitlines() if "keeper.py" in ln)

    def keeper_state_mtimes(self):
        path = f"{self.state_dir}/keeper-state.json"
        m1 = self.mtime(path)
        self.sleeper(60)
        return m1, self.mtime(path)

    def retire_invariants(self, ids):
        marker = f"{self.state_dir}/ledger-verify-retired.txt"
        if not self.fs.exists(marker):
            raise NotImplementedError(f"retire {', '.join(ids)} in the tower ledger_verify.py by hand, then create {marker}")

    def run_verifier(self):
        code, out = self.runner(["python3", os.path.expanduser(self.verifier)], cwd=os.path.dirname(os.path.expanduser(self.verifier)))
        failing = sorted({i for ln in out.splitlines() if "fail" in ln.lower() for i in re.findall(r"\bI[0-9]+\b", ln)}) if code != 0 else []
        return {"exit": code, "failing": failing}

    def drift_check(self):
        code, out = self.runner(["python3", "tools/drift_daily.py", "--kv"], cwd=self.repo)
        return {"not_checked": [] if code == 0 else [f"exit {code}: " + ([ln for ln in out.splitlines() if ln.strip()][-1:] or [""])[0]]}

    def shadow_daily(self):
        return {"exit": self.runner(["python3", "tools/shadow_daily.py", "--kv"], cwd=self.repo)[0]}

    def restore_cron_line(self, text):
        """Put the saved lines back: append the ones the live crontab lacks (nothing is removed); the live crontab is saved first to a new file."""
        cur = self._run(["crontab", "-l"])
        miss = [ln for ln in text.splitlines() if ln.strip() and ln not in cur.splitlines()]
        if not miss:
            return
        self.fs.write_new(f"{self.state_dir}/crontab-before-restore-{self.now().replace(' ', '_').replace(':', '')}.txt", cur)
        new = cur + ("" if cur.endswith("\n") or not cur else "\n") + "\n".join(miss) + "\n"
        if self.crontab_writer(new) != 0:
            raise RuntimeError("crontab - failed")

    def load_record(self):
        """The record read from the file: the last line of each step wins. A line that cannot be read stops the run (RecordUnreadable)."""
        if not self.fs.exists(self.record_path):
            return {}
        rec = {}
        try:
            for ln in self.fs.read(self.record_path).splitlines():
                if not ln.strip():
                    continue
                j = json.loads(ln)
                if not isinstance(j, dict) or not isinstance(j.get("step"), str) or not isinstance(j.get("result"), dict):
                    raise ValueError("bad line")
                rec[j["step"]] = j["result"]
        except (OSError, ValueError) as e:
            raise RecordUnreadable(f"record file unreadable: {self.record_path} ({type(e).__name__})") from e
        return rec

    def record_history(self, step):
        """Every result line of one step in file order (retries included); [] when none."""
        if not self.fs.exists(self.record_path):
            return []
        out = []
        for ln in self.fs.read(self.record_path).splitlines():
            try:
                j = json.loads(ln)
            except ValueError:
                continue
            if isinstance(j, dict) and j.get("step") == step and isinstance(j.get("result"), dict):
                out.append(j["result"])
        return out

    def save_record(self, rec):
        """Append one line per step whose result is new or changed (never rewrites the file)."""
        have = self.load_record()
        for step, res in rec.items():
            if have.get(step) != res:
                self.fs.append(self.record_path, json.dumps({"step": step, "result": res}, sort_keys=True) + "\n")

    def _stage(self):
        """The ticket's stage in the engine ledger (ledger.load_state), read through the runner; None when it cannot be read."""
        code, out = self.runner(["python3", "-c", STAGE_SNIPPET, self.db, str(self.test_ticket)], cwd=self.engine_dir)
        lines = [ln.strip() for ln in out.splitlines() if ln.strip()]
        return lines[-1] if code == 0 and lines else None

    def move_test_ticket(self):
        """Step H: move the hand-made test ticket with bifrost.back_move (--apply), read the ledger before and after. -> {from, to} or {not_checked: why}."""
        if not self.test_ticket:
            return {"not_checked": "no test ticket given"}
        if not self.allow_apply:
            return {"not_checked": "moving the test ticket needs --go"}
        if self.kv:
            return self._move_test_ticket_kv()
        before = self._stage()
        if before is None or not (before.isascii() and before.isdigit()):
            return {"not_checked": f"stage of ticket {self.test_ticket} before the move not read as a number: {before!r}"}
        frm = int(before)
        to = str(self.test_to if self.test_to is not None else frm + 1)
        argv = ["python3", "-m", "bifrost.back_move", "--db", self.db, "--ts", str(self.ts), "--ticket", str(self.test_ticket), "--to", to, "--apply"]
        if self.test_bodies:
            argv += ["--bodies", self.test_bodies]
        code, out = self.runner(argv, cwd=self.engine_dir)
        last = ([ln for ln in out.splitlines() if ln.strip()] or [""])[-1]
        if code != 0 or not last:
            return {"not_checked": f"back_move exit {code}, output {last!r}; the ticket is not reported as moved"}
        after = self._stage()
        if after is None or not (after.isascii() and after.isdigit()):
            return {"not_checked": f"stage after the move not read as a number: {after!r}"}
        return {"from": frm, "to": int(after)}

    def _move_test_ticket_kv(self):
        """Step H on the KV ledger: stage read through kv_ledger.engine_view before and after, the move is bifrost.back_move --kv --apply (no --db, no --ts)."""
        before = self.kv_stage_reader(str(self.test_ticket))
        if not isinstance(before, int) or isinstance(before, bool):
            return {"not_checked": f"stage of ticket {self.test_ticket} before the move not read from the KV as a number: {before!r}"}
        to = str(self.test_to if self.test_to is not None else before + 1)
        argv = ["python3", "-m", "bifrost.back_move", "--kv", "--ticket", str(self.test_ticket), "--to", to, "--apply"]
        code, out = self.runner(argv, cwd=self.engine_dir)
        last = ([ln for ln in out.splitlines() if ln.strip()] or [""])[-1]
        if code != 0 or not last:
            return {"not_checked": f"back_move --kv exit {code}, output {last!r}; the ticket is not reported as moved"}
        after = self.kv_stage_reader(str(self.test_ticket))
        if not isinstance(after, int) or isinstance(after, bool):
            return {"not_checked": f"stage after the move not read from the KV as a number: {after!r}"}
        return {"from": before, "to": after}

    def stop_board_writes(self):
        """Comment out (prefix '#PAUSED-<tag> ') the live crontab lines that match board_pattern, after saving them to <board_base>.txt + .md5 (never overwritten).
        -> {status, seen[, path, md5]}: ok (lines paused), already_applied (every matching line is already commented out), not_checked (no match at all, a bad pattern, a save file that differs, a failed write). Never raises."""
        try:
            pat = re.compile(self.board_pattern)
            cur = self.crontab()
            hits = [ln for ln in cur.splitlines() if pat.search(ln)]
            live = [ln for ln in hits if not ln.lstrip().startswith("#")]
            path = self.board_base + ".txt"
            if not hits:
                return {"status": "not_checked", "seen": f"no crontab line matches {self.board_pattern!r}, commented or not: nothing was stopped"}
            if not live:
                extra = {"path": path} if self.fs.exists(path) else {}
                return dict({"status": "already_applied", "seen": f"all {len(hits)} matching board lines are already commented out: nothing changed"}, **extra)
            body = "\n".join(live)
            if self.fs.exists(path):
                if self.fs.read(path) != body or _md5(body) not in (self.fs.read(path + ".md5") if self.fs.exists(path + ".md5") else ""):
                    return {"status": "not_checked", "seen": f"saved file {path} exists and differs or does not match its md5: not overwritten, nothing paused"}
            else:
                self.fs.write_new(path, body)
                self.fs.write_new(path + ".md5", f"{_md5(body)}  {path}\n")
            tag = "#PAUSED-" + self.now()[:5] + "-board "
            new = "\n".join(tag + ln if ln in live else ln for ln in cur.splitlines()) + "\n"
            if self.crontab_writer(new) != 0:
                return {"status": "not_checked", "seen": "crontab - failed: nothing paused (the lines are saved)", "path": path}
            return {"status": "ok", "seen": f"paused {len(live)} board line(s), saved to {path} md5 {_md5(body)}", "path": path, "md5": _md5(body)}
        except Exception as e:  # noqa: BLE001 - never raises
            return {"status": "not_checked", "seen": f"{type(e).__name__}: {e}"}

    def _save_new(self, path, text):
        """Save text and its md5 beside it, never overwritten. True when saved or already saved with the same text; False when a different file is there."""
        if self.fs.exists(path):
            return self.fs.read(path) == text and _md5(text) in (self.fs.read(path + ".md5") if self.fs.exists(path + ".md5") else "")
        self.fs.write_new(path, text)
        self.fs.write_new(path + ".md5", f"{_md5(text)}  {path}\n")
        return True

    def retire_keeper_state(self):
        """After the cutover apply: copy the Keeper state file aside (md5), rename the original to <name>.retired-<ts> (never deleted); save the three KV keys (md5), NOT removed.
        -> {status, seen, file}: status is not_checked as long as the KV keys stay (always); `file` is ok, already_applied or not_checked. Never raises."""
        try:
            path = self.keeper_state
            if not path:
                return {"status": "not_checked", "file": "not_checked", "seen": "no keeper state path given"}
            path = os.path.expanduser(path)
            retired = f"{path}.retired-{self.ts}"
            if not self.fs.exists(path):
                f = "already_applied" if self.fs.exists(retired) else "not_checked"
                part = f"keeper state file already renamed to {retired}" if f == "already_applied" else f"keeper state file {path} not found"
            else:
                body = self.fs.read(path)
                if self.fs.exists(retired) or not self._save_new(f"{self.state_dir}/keeper-state-saved-{self.ts}.json", body):
                    f, part = "not_checked", f"saved copy or {retired} already exists and differs: nothing renamed"
                else:
                    self.fs.rename(path, retired)
                    f, part = "ok", f"keeper state file copied to {self.state_dir}/keeper-state-saved-{self.ts}.json md5 {_md5(body)}, renamed to {retired}"
            kv = []
            for key in KV_KEYS:
                val = self.kv_reader(key)
                if val is None:
                    kv.append(f"{key} absent")
                elif self._save_new(f"{self.state_dir}/keeper-kv-{key}-{self.ts}.json", val):
                    kv.append(f"{key} saved md5 {_md5(val)}")
                else:
                    kv.append(f"{key} save file differs")
            return {"status": "not_checked", "file": f, "seen": f"{part}; {'; '.join(kv)}; {KV_NOT_REMOVED}"}
        except Exception as e:  # noqa: BLE001 - never raises
            return {"status": "not_checked", "file": "not_checked", "seen": f"{type(e).__name__}: {e}"}

    def restore_keeper_state(self):
        """Rollback: rename <name>.retired-<ts> back, only if its md5 equals the saved copy's. -> None when there is nothing to do, else {status, seen}."""
        if not self.keeper_state:
            return None
        path = os.path.expanduser(self.keeper_state)
        retired, saved = f"{path}.retired-{self.ts}", f"{self.state_dir}/keeper-state-saved-{self.ts}.json"
        if not self.fs.exists(retired):
            return None
        if self.fs.exists(path):
            return {"status": "not_checked", "seen": f"{path} exists again: keeper state not renamed back"}
        md = self.fs.read(saved + ".md5") if self.fs.exists(saved + ".md5") else ""
        if _md5(self.fs.read(retired)) not in md:
            return {"status": "not_checked", "seen": f"{retired} does not match its saved md5: keeper state not renamed back"}
        self.fs.rename(retired, path)
        return {"status": "ok", "seen": f"keeper state file renamed back to {path}"}

    def __getattr__(self, name):
        raise AttributeError(name)
