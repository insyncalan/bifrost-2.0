"""P1-06 gaps: backup + checksum after each write. The first tests read the backup after a run of writes; these pin it write by write.
Pinned: the backup grows by one line at each accepted write and holds that event with the chain value of the ledger so far; a duplicate, a rejected and a conflicting write add no line;
a replayed item is backed up at once; verify names a changed checksum, a changed event (checksums made again) and a missing line; a restore tells the number of events (0, 1, many, a half written last line left out); a ledger with no backup file is told; a restore refuses a changed checksum and a path that is there.
Run: cd engine && python3 -m unittest tests.test_p1_06_gaps"""
import hashlib
import json
import os
import unittest
from pathlib import Path

from tests.test_p1_ledger_gateway import Case, T0, env


def sha(prev, event_row):
    body = json.dumps(event_row, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256((prev + body).encode("utf-8")).hexdigest()


class BackupAfterEachWrite(Case):
    def backup(self):
        return [json.loads(x) for x in Path(self.path + ".backup.jsonl").read_text(encoding="utf-8").splitlines()]

    def test_1_each_accepted_write_adds_one_line_with_the_chain_value_so_far(self):
        for i in range(1, 4):
            self.gw.append(env(seq=i, kind="TICKET_CREATED" if i == 1 else "HOLD_SET"))
            lines = self.backup()
            self.assertEqual(len(lines), i)
            self.assertEqual(lines[-1]["event"]["seq"], i)
            self.assertEqual(lines[-1]["sha256"], self.gw.checksum())
            self.assertEqual(len(lines[-1]["sha256"]), 64)

    def test_2_the_checksum_of_a_line_is_the_sha256_of_the_line_before_plus_its_event(self):
        self.gw.append(env())
        self.gw.append(env(seq=2, kind="HOLD_SET"))
        a, b = self.backup()
        self.assertEqual(a["sha256"], sha("", a["event"]))
        self.assertEqual(b["sha256"], sha(a["sha256"], b["event"]))
        self.assertNotEqual(a["sha256"], b["sha256"])

    def test_3_a_duplicate_a_rejected_and_a_conflicting_write_add_no_line(self):
        self.assertEqual(self.gw.append(env())["status"], "accepted")
        before = Path(self.path + ".backup.jsonl").read_bytes()
        self.assertEqual(self.gw.append(env())["status"], "duplicate")
        self.assertEqual(self.gw.append(env(kind="READY_CHECK_PASSED"))["status"], "rejected")
        self.assertEqual(self.gw.append(env(seq=1, sid="other-1", kind="HOLD_SET"))["status"], "conflict")
        self.assertEqual(Path(self.path + ".backup.jsonl").read_bytes(), before)
        self.assertEqual(self.gw.verify_backup(), [])

    def test_4_an_event_taken_in_by_a_replay_is_in_the_backup_at_once(self):
        e = env(sid="late")
        del e["seq"]
        self.dume.queue_out(self.path, e, T0)
        self.assertEqual(self.gw.replay()["applied"], 1)
        lines = self.backup()
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0]["sha256"], self.gw.checksum())

    def test_5_verify_names_a_changed_checksum_and_a_missing_last_line(self):
        self.gw.append(env())
        self.gw.append(env(seq=2, kind="HOLD_SET"))
        p = Path(self.path + ".backup.jsonl")
        good = p.read_text(encoding="utf-8")
        first = json.loads(good.splitlines()[0])
        p.write_text(good.replace(first["sha256"], "0" * 64), encoding="utf-8")
        found = self.gw.verify_backup()
        self.assertEqual(len(found), 1, found)
        self.assertTrue(found[0].startswith("line 1 of the backup does not chain"), found)
        p.write_text(good.splitlines()[0] + "\n", encoding="utf-8")
        self.assertEqual(self.gw.verify_backup(), ["the ledger holds 2 event(s), the backup 1"])

    def test_6_a_gateway_with_no_backup_says_so_and_a_missing_file_is_not_called_good(self):
        gw = self.dume.Gateway(os.path.join(self.dir.name, "other.db"), backup=False, now=lambda: T0)
        self.addCleanup(gw.close)
        self.assertEqual(gw.verify_backup(), ["there is no backup file"])
        self.gw.append(env())
        os.remove(self.path + ".backup.jsonl")
        with self.assertRaises(FileNotFoundError):
            self.gw.verify_backup()

    def test_7_a_restore_refuses_a_changed_checksum_and_a_path_that_is_there(self):
        self.gw.append(env())
        self.gw.append(env(seq=2, kind="HOLD_SET"))
        p = Path(self.path + ".backup.jsonl")
        good = p.read_text(encoding="utf-8")
        new = os.path.join(self.dir.name, "again.db")
        p.write_text(good.replace("HOLD_SET", "HOLD_SEX"), encoding="utf-8")
        with self.assertRaises(ValueError) as c:
            self.dume.restore(str(p), new)
        self.assertEqual(str(c.exception), "line 2 of the backup does not chain: nothing was restored")
        self.assertFalse(os.path.exists(new))
        p.write_text(good, encoding="utf-8")
        with self.assertRaises(FileExistsError):
            self.dume.restore(str(p), self.path)

    def test_8_verify_names_an_event_changed_with_its_checksum_chain_made_again(self):
        self.gw.append(env())
        self.gw.append(env(seq=2, kind="HOLD_SET"))
        self.gw.append(env(seq=3, kind="HOLD_CLEARED"))
        p = Path(self.path + ".backup.jsonl")
        a, b, c = self.backup()
        b["event"]["ts"] += 1
        b["sha256"] = sha(a["sha256"], b["event"])
        c["sha256"] = sha(b["sha256"], c["event"])
        p.write_text("".join(json.dumps(x) + "\n" for x in (a, b, c)), encoding="utf-8")
        self.assertEqual(self.gw.verify_backup(), ["line 2 of the backup is not event 2 of the ledger"])

    def test_9_a_restore_tells_the_number_of_events_for_none_one_and_many(self):
        for n in (0, 1, 4):
            with self.subTest(events=n):
                gw = self.dume.Gateway(os.path.join(self.dir.name, f"src{n}.db"), now=lambda: T0)
                self.addCleanup(gw.close)
                for i in range(1, n + 1):
                    gw.append(env(seq=i, kind="TICKET_CREATED" if i == 1 else "HOLD_SET"))
                b = os.path.join(self.dir.name, f"src{n}.db.backup.jsonl")
                if n == 0:
                    Path(b).write_text("", encoding="utf-8")
                self.assertEqual(self.dume.restore(b, os.path.join(self.dir.name, f"new{n}.db")), n)

    def test_10_a_restore_counts_the_whole_events_and_not_a_half_written_last_line(self):
        self.gw.append(env())
        self.gw.append(env(seq=2, kind="HOLD_SET"))
        p = Path(self.path + ".backup.jsonl")
        p.write_text(p.read_text(encoding="utf-8") + '{"event": {"tick', encoding="utf-8")
        self.assertEqual(self.dume.restore(str(p), os.path.join(self.dir.name, "cut.db")), 2)

    def test_11_verify_names_a_backup_longer_than_the_ledger(self):
        self.gw.append(env())
        self.gw.append(env(seq=2, kind="HOLD_SET"))
        p = Path(self.path + ".backup.jsonl")
        a, b = self.backup()
        extra = dict(b["event"], id=b["event"]["id"] + 1, seq=3, source_id="1712-3")      # a whole, chained line the ledger does not hold
        line = {"event": extra, "sha256": sha(b["sha256"], extra)}
        p.write_text(p.read_text(encoding="utf-8") + json.dumps(line) + "\n", encoding="utf-8")
        self.assertEqual(self.gw.verify_backup(), ["the ledger holds 2 event(s), the backup 3"])

    def test_12_the_text_for_a_line_that_does_not_chain_is_exactly_this(self):
        self.gw.append(env())
        self.gw.append(env(seq=2, kind="HOLD_SET"))
        p = Path(self.path + ".backup.jsonl")
        good = p.read_text(encoding="utf-8")
        second = json.loads(good.splitlines()[1])
        p.write_text(good.replace(second["sha256"], "0" * 64), encoding="utf-8")
        self.assertEqual(self.gw.verify_backup(), ["line 2 of the backup does not chain: its checksum is not the one of its event after line 1"])


if __name__ == "__main__":
    unittest.main()
