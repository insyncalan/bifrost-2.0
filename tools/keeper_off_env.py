"""P6 (row 1825): the REAL env for tools/keeper_off.py, steps A to I. Steps A to D are READ-ONLY except step B's one save (file + md5) under the state folder.
Steps E to I run only with `--go "<Alan's word>"` (allow_apply=True); every one of them goes through the same runner/fs/crontab_writer, so tests use fakes. Not built (raise NotImplementedError, the step is recorded not_checked): move_test_ticket, stop_board_writes; retire_invariants needs a hand marker file.
The RECORD is a file under the state folder, `<record_name>.jsonl`, one JSON line {"step","result"} appended (flushed, fsynced) as each step result is saved; the last line of a step wins. A line that cannot be read raises RecordUnreadable: the run stops, never ok.
Every subprocess and file call goes through two injected objects so tests use fakes (no crontab, no network, no disk):
  runner(argv, cwd=None) -> (exit_code, stdout_text)     real: subprocess.run, no shell
  fs: exists(path), read(path), write_new(path, text)   real: RealFs(state_dir); write_new refuses an existing file and any path outside the state folder
A runner/fs error (non-zero exit where one is required, missing file) raises: keeper_off.run_step records it "not_checked", never ok.
Env methods for steps E to I (ps, state file, verifier, drift, rollback) are NOT built: calling one raises NotImplementedError."""
import datetime
import json
import os
import re
import shutil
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


class RecordUnreadable(RuntimeError):
    pass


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
                 crontab_writer=real_crontab_writer, sleeper=time.sleep, mtime=None, verifier="~/wo/ledger_verify.py"):
        self.state_dir = os.path.expanduser(state_dir)
        self.repo, self.engine_dir, self.runner = repo, engine_dir, runner
        self.fs = fs if fs is not None else RealFs(state_dir)
        self.clock = clock or (lambda: datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=4))))
        self.feed_logs = feed_logs or FEED_LOGS
        self.allow_apply, self.crontab_writer, self.sleeper, self.verifier = allow_apply, crontab_writer, sleeper, verifier
        self.mtime = mtime or (lambda p: os.path.getmtime(os.path.expanduser(p)))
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
        failing = sorted({i for ln in out.splitlines() if "fail" in ln.lower() for i in re.findall(r"\bI\d+\b", ln)}) if code != 0 else []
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

    def save_record(self, rec):
        """Append one line per step whose result is new or changed (never rewrites the file)."""
        have = self.load_record()
        for step, res in rec.items():
            if have.get(step) != res:
                self.fs.append(self.record_path, json.dumps({"step": step, "result": res}, sort_keys=True) + "\n")

    def __getattr__(self, name):
        if name in ("move_test_ticket", "stop_board_writes"):
            raise NotImplementedError(f"{name}: not built, no mechanism for it is in this repo")
        raise AttributeError(name)
