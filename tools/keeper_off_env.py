"""P6 (row 1825): the REAL env for tools/keeper_off.py, steps A to D only. READ-ONLY except step B's one save (file + md5) under the state folder.
Every subprocess and file call goes through two injected objects so tests use fakes (no crontab, no network, no disk):
  runner(argv, cwd=None) -> (exit_code, stdout_text)     real: subprocess.run, no shell
  fs: exists(path), read(path), write_new(path, text)   real: RealFs(state_dir); write_new refuses an existing file and any path outside the state folder
A runner/fs error (non-zero exit where one is required, missing file) raises: keeper_off.run_step records it "not_checked", never ok.
Env methods for steps E to I (ps, state file, verifier, drift, rollback) are NOT built: calling one raises NotImplementedError."""
import datetime
import os
import subprocess

FEED_LOGS = {"clark-plan": "~/bifrost-shadow-v2/logs/feed.out", "clark": "~/bifrost-shadow-v2/logs/feed-clark.out"}  # from the runbook, step C


def real_runner(argv, cwd=None):
    p = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=120, check=False)
    return p.returncode, p.stdout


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


class RealEnv:
    def __init__(self, state_dir, repo, engine_dir, runner=real_runner, fs=None, clock=None, feed_logs=None):
        self.state_dir = os.path.expanduser(state_dir)
        self.repo, self.engine_dir, self.runner = repo, engine_dir, runner
        self.fs = fs if fs is not None else RealFs(state_dir)
        self.clock = clock or (lambda: datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=4))))
        self.feed_logs = feed_logs or FEED_LOGS
        self.record = {}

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
        self.fs.write_new(path, text)  # new files only, inside the state folder (step B's save + md5)

    def cutover(self, args):
        if "--apply" in args or "--add" in args:
            raise PermissionError("steps A to D never run the cutover with --apply or --add")
        code, out = self.runner(["python3", "-m", "bifrost.cutover"] + list(args), cwd=self.engine_dir)
        return code, out

    def cutover_kv(self, args):
        """Step D on the KV ledger: bifrost.cutover ... --kv, dry. Never --apply, --add or --db (the cutover refuses --kv with --db)."""
        if "--apply" in args or "--add" in args or "--db" in args:
            raise PermissionError("step D --kv never runs the cutover with --apply, --add or --db")
        if "--kv" not in args:
            raise PermissionError("cutover_kv needs --kv")
        return self.runner(["python3", "-m", "bifrost.cutover"] + list(args), cwd=self.engine_dir)

    def load_record(self):  # in memory only: nothing is written for the record
        return dict(self.record)

    def save_record(self, rec):
        self.record = dict(rec)

    def __getattr__(self, name):
        if name in ("ps_keeper", "keeper_state_mtimes", "retire_invariants", "run_verifier", "drift_check", "shadow_daily", "move_test_ticket", "restore_cron_line", "stop_board_writes"):
            raise NotImplementedError(f"{name}: steps E to I are Alan's go, not built")
        raise AttributeError(name)
