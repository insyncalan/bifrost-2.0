"""P9b shadow sink: the shadow file of the hourly script. It holds what the drift check WOULD have done (board fix orders, alerts) as JSON lines, one per line, sorted keys,
and one run record {"kind": "RUN", "now", "exit"} per run, so a day's runs can be counted. Append only; nothing here reads or writes the board or GitHub.
A last line torn by a crash (no newline) is closed with a newline before the next append, so it stays one unreadable line and never swallows a new one.
Rotation and the size cap: bifrost.logrotate (by Dubai day, MAX_BYTES with a suffix, kept RETAIN_DAYS, NOT CHECKED when the total cap is passed; nothing is ever cut), once per run before the sink opens. LIMIT: those size and retention values are tunable guesses, not measured."""
import json


class Sink:
    def __init__(self, path):
        self.path = path

    def __enter__(self):
        self.f = open(self.path, "a+", encoding="utf-8")
        size = self.f.seek(0, 2)
        if size:
            self.f.seek(size - 1)
            if self.f.read(1) != "\n":
                self.f.write("\n")
        return self

    def __exit__(self, *exc):
        self.f.close()

    def emit(self, o):
        self.f.write(json.dumps(o, sort_keys=True, default=str) + "\n")
        self.f.flush()

    def run_record(self, now, exit_code):
        self.emit({"kind": "RUN", "now": now, "exit": exit_code})
