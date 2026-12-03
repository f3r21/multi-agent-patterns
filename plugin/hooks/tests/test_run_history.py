"""Per-run run_id and run history (ADR-0008 §1, §8): consecutive runs in one session, resume and fork."""
import glob
import json
import os
import time

from helpers import S1, S3, HookTestCase, rs


class RunHistoryTest(HookTestCase):
    def setUp(self):
        super().setUp()
        self.confirm()

    def history(self):
        out = {}
        for path in glob.glob(os.path.join(rs.history_dir(self.root), "*.json")):
            with open(path) as f:
                out[os.path.basename(path)[:-5]] = json.load(f)
        return out

    def test_consecutive_runs_get_distinct_ids_and_keep_the_first_run(self):
        first = self.start_run()
        rs.update(self.root, S1, lambda r: r.update(iterations=2, verdict={"verdict": "PASS", "diff_sha": "abc"}))
        rs.end(self.root, S1)
        second = self.start_run(pattern="lanes")
        self.assertEqual((first["run_id"], second["run_id"]), (S1 + "-1", S1 + "-2"))
        archived = self.history()["{}-1@{}".format(S1, S1)]
        self.assertEqual((archived["status"], archived["iterations"], archived["verdict"]["verdict"]), ("ended", 2, "PASS"))
        current = self.run_state()
        self.assertEqual((current["run_id"], current["status"], current["verdict"]), (S1 + "-2", "active", None))

    def test_third_run_numbers_after_the_history(self):
        for _ in range(2):
            self.start_run()
            rs.end(self.root, S1)
        self.assertEqual(self.start_run()["run_id"], S1 + "-3")
        self.assertEqual(len(self.history()), 2)

    def test_resume_keeps_the_run_and_its_id(self):
        run_id = self.start_run()["run_id"]
        p = self.payload("sessionstart_fork", session_id=S1, source="resume")
        r = self.run_hook("on_session_start.py", p)
        self.assertExit(r, 0)
        self.assertEqual(r.stdout.strip(), "")
        self.assertEqual((self.run_state()["run_id"], self.run_state()["status"]), (run_id, "active"))
        self.assertEqual(self.history(), {})

    def test_fork_adopt_keeps_run_id_and_archives_the_fork_past_run(self):
        self.start_run(sid=S3, pattern="review")
        rs.end(self.root, S3)
        run_id = self.start_run()["run_id"]
        rs.adopt(self.root, S3, S1)
        self.assertEqual(self.run_state(S3)["run_id"], run_id)
        self.assertIn("{}-1@{}".format(S3, S3), self.history())
        # The parent's 'adopted' entry goes to history on the parent's next start.
        self.assertEqual(self.start_run()["run_id"], S1 + "-2")
        self.assertEqual(self.history()["{}@{}".format(run_id, S1)]["status"], "adopted")

    def test_adopted_run_archived_by_both_sessions_does_not_collide(self):
        run_id = self.start_run()["run_id"]
        rs.adopt(self.root, S3, S1)
        rs.end(self.root, S3)
        self.start_run(sid=S3)
        self.start_run()
        h = self.history()
        self.assertEqual((h["{}@{}".format(run_id, S1)]["status"], h["{}@{}".format(run_id, S3)]["status"]),
                         ("adopted", "ended"))

    def test_expired_run_is_archived_as_expired(self):
        self.start_run()
        rs.update(self.root, S1, lambda r: r.update(started_at=time.time() - 13 * 3600))
        self.assertEqual(self.start_run()["run_id"], S1 + "-2")
        self.assertEqual(self.history()["{}-1@{}".format(S1, S1)]["status"], "expired")

    def test_legacy_run_without_suffix_is_archived_without_collision(self):
        self.start_run()
        rs.update(self.root, S1, lambda r: r.update(run_id=S1, status="ended"))
        self.assertEqual(self.start_run()["run_id"], S1 + "-1")
        self.assertIn("{}@{}".format(S1, S1), self.history())

    def test_history_is_not_a_live_run(self):
        self.start_run()
        rs.end(self.root, S1)
        self.start_run()
        self.assertEqual([sid for sid, _ in rs.active_runs(self.root)], [S1])

    def test_two_ephemeral_reviews_leave_two_history_entries(self):
        for _ in range(3):
            self.assertExit(self.run_hook("on_run_entry.py", self.payload("pretooluse_workflow_review")), 0)
            self.assertExit(self.run_hook("on_workflow_launched.py", self.payload("posttooluse_workflow_review_launched")), 0)
            self.assertExit(self.run_hook("on_verdict.py", self.payload("userpromptsubmit_review_notification")), 0)
        h = self.history()
        self.assertEqual(sorted(h), ["{}-1@{}".format(S1, S1), "{}-2@{}".format(S1, S1)])
        self.assertTrue(all(r["review"]["verdict"] == "APPROVE" and r["status"] == "ended" for r in h.values()))
        self.assertEqual((self.run_state()["run_id"], self.run_state()["review"]["verdict"]), (S1 + "-3", "APPROVE"))

