"""Row 2409 (Bifrost Defect): no tick called merged_to_5.py --flag-stuck, so a stage 2 row whose PR is merged was never flagged to its owner and jarvis (row 2391 AP1 not met live).
The cron's mover step now passes `--flag-stuck <pr-merged folder>/stuck-seen.json`. The flag is dry exactly when the move is dry (the mover sends only with --apply, and the cron adds --apply only for a real apply-move file).
Stub tools in a tmp dir; no live KV, no Dum-E, no sender."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, HERE)
from test_defect_2249 import Base  # noqa: E402

WRAPPER = os.path.join(ROOT, "tools", "pr_merged_cron.sh")


class FlagStuck(Base):
    def moves(self):
        return [x for x in self.got() if x.startswith("move ")]

    def test_the_mover_step_passes_flag_stuck_with_the_seen_file(self):      # AP1
        self.run_wrapper()
        seen = os.path.join(self.pd, "stuck-seen.json")
        self.assertEqual(len(self.moves()), 1, self.got())
        self.assertIn("--flag-stuck %s" % seen, self.moves()[0])
        self.assertEqual(self.moves()[0].count("--flag-stuck"), 1)

    def test_the_flag_is_dry_exactly_when_the_move_is_dry(self):      # AP2
        self.run_wrapper()
        self.assertFalse(any("--apply" in x for x in self.moves()), self.moves())      # no apply-move file: dry, so the flag prints WOULD FLAG and sends nothing
        self.go_live(link=False, move=True)
        self.run_wrapper()
        live = self.moves()[-1]
        self.assertTrue(live.endswith("--apply"), live)
        self.assertIn("--flag-stuck", live)
        os.remove(self.flagm)
        os.symlink(self.list, self.flagm)      # a symlink is no apply file
        self.run_wrapper()
        self.assertNotIn("--apply", self.moves()[-1])
        os.remove(self.flagm)
        open(self.flagm, "w").close()      # an empty file is no apply file
        self.run_wrapper()
        self.assertNotIn("--apply", self.moves()[-1])

    def test_a_failing_flag_part_does_not_change_the_exit_status_rules(self):      # AP3
        self.mover = self.stub("mover_fail.py", "move", rc=2)      # the mover returns what merged_to_5.py returns when a flag part is NOT CHECKED
        rc, o, e = self.run_wrapper(PR_MERGED_MOVER=self.mover)
        self.assertEqual(rc, 2, o + e)
        self.assertIn("mover=2", self.log_lines()[0])
        self.mover = self.stub("mover_ok.py", "move", rc=0)
        rc, o, e = self.run_wrapper(PR_MERGED_MOVER=self.mover)
        self.assertEqual(rc, 0, o + e)

    def test_everything_else_in_the_cron_is_unchanged(self):      # AP4
        text = open(WRAPPER).read()
        self.assertIn('step link "$PY" "$TOOL" --prs "$LIST" "${APPLYL[@]}"; L=$?', text)
        self.assertIn('step gstate "$PY" "$GSTATE" --kv --prs "$LIST" "${APPLYG[@]}"; G=$?', text)
        self.assertEqual(text.count("--flag-stuck"), 1)
        self.run_wrapper()
        self.assertEqual([x for x in self.got() if x.startswith("link ")], ["link --prs %s" % self.list])
        self.assertEqual(len(self.log_lines()), 1)

    def test_the_seen_file_lives_in_the_pr_merged_folder_and_is_not_made_by_the_cron(self):      # AP5 (the dry live line is shown in the PR body)
        self.run_wrapper()
        self.assertFalse(os.path.exists(os.path.join(self.pd, "stuck-seen.json")))      # the mover makes it only when it sends a flag


if __name__ == "__main__":
    unittest.main()
