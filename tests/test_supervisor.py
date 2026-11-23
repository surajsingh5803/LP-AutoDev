import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from lp_autodev.storage import Store
from lp_autodev.supervisor import Supervisor
from lp_autodev.engine import RunResult


class FakeEngine:
    def __init__(self, decisions=None, execution_complete=True):
        self.decisions=decisions or []
        self.execution_complete=execution_complete
        self.executing=False
        self.overlap=False
        self.executions=0
        self.reviews=0

    def execute(self, repo_path, prompt):
        self.executing=True
        self.executions+=1
        self.executing=False
        return RunResult(self.execution_complete,0,"Executed test milestone",[{"type":"turn.completed"}],
                         "forced incomplete turn" if not self.execution_complete else "")

    def review(self, repo_path, prompt):
        if self.executing:
            self.overlap=True
        self.reviews+=1
        d=self.decisions.pop(0)
        return RunResult(True,0,json.dumps(d),[{"type":"turn.completed"}])


def decision(mode, next_prompt="", title="", instructions=""):
    return {"decision":mode,"summary":"Reviewed result","next_prompt":next_prompt,
            "manual_title":title,"manual_instructions":instructions,"evidence":["Test evidence"],"risks":[]}


class SupervisorTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.repo=Path(self.tmp.name)/"code"
        self.repo.mkdir()
        (self.repo/".git").mkdir()
        self.store=Store(Path(self.tmp.name)/"state.sqlite3")
        self.pid=self.store.add_project("Test",str(self.repo),"Ship verified software",[["python","--version"]])
        self.emails=[]
        self.mailer=lambda name,title,details,aid: (self.emails.append((title,details,aid)) or True,"test sent")

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_execution_finishes_before_review_and_queues_next_task(self):
        engine=FakeEngine([decision("continue","Add unit tests")])
        s=Supervisor(self.store,engine,self.mailer)
        msg=s.step(self.pid)
        self.assertIn("queued",msg)
        self.assertFalse(engine.overlap)
        self.assertEqual(engine.reviews,1)
        self.assertEqual([x["status"] for x in self.store.tasks(self.pid)],["done","ready"])

    def test_incomplete_execution_pauses_without_review(self):
        engine=FakeEngine(execution_complete=False)
        s=Supervisor(self.store,engine,self.mailer)
        msg=s.step(self.pid)
        self.assertIn("did not finish",msg)
        self.assertEqual(engine.reviews,0)
        self.assertEqual(self.store.tasks(self.pid)[0]["status"],"paused_interrupted")

    def test_manual_email_and_independent_work(self):
        engine=FakeEngine([decision("manual","Work on UI", "Add secret to Render", "Set TOKEN in service environment")])
        s=Supervisor(self.store,engine,self.mailer)
        result=s.step(self.pid)
        self.assertIn("independent",result)
        self.assertEqual(len(self.emails),1)
        self.assertEqual(self.store.tasks(self.pid)[0]["status"],"waiting_manual")
        self.assertEqual(self.store.tasks(self.pid)[1]["status"],"ready")
        aid=self.store.manual_actions(self.pid)[0]["id"]
        self.store.resolve_manual(aid)
        self.assertEqual(self.store.tasks(self.pid)[0]["status"],"ready")

    def test_goal_completion_with_owner_configured_checks(self):
        engine=FakeEngine([decision("complete")])
        s=Supervisor(self.store,engine,self.mailer)
        msg=s.step(self.pid)
        self.assertEqual(msg,"Goal verified complete")
        self.assertEqual(self.store.project(self.pid)["state"],"completed")

    def test_goal_cannot_finish_without_checks(self):
        self.store.execute("UPDATE projects SET verify_json='[]' WHERE id=?",(self.pid,))
        engine=FakeEngine([decision("complete")])
        s=Supervisor(self.store,engine,self.mailer)
        msg=s.step(self.pid)
        self.assertIn("queued",msg)
        self.assertEqual(self.store.project(self.pid)["state"],"active")

    def test_failed_check_overrides_false_completion(self):
        self.store.execute("UPDATE projects SET verify_json=? WHERE id=?",
                           (json.dumps([["python","-c","raise SystemExit(3)"]]),self.pid))
        engine=FakeEngine([decision("complete")])
        s=Supervisor(self.store,engine,self.mailer)
        msg=s.step(self.pid)
        self.assertIn("queued",msg)
        self.assertEqual(self.store.project(self.pid)["state"],"active")

    def test_auto_publish_only_after_passing_checks(self):
        branch = "lp-autodev/012345abcdef"
        self.store.execute("UPDATE projects SET publish_branch=? WHERE id=?", (branch,self.pid))
        engine = FakeEngine([decision("continue", "Next milestone")])
        with patch("lp_autodev.supervisor.publish_verified", return_value="Pushed") as published:
            Supervisor(self.store,engine,self.mailer).step(self.pid)
        published.assert_called_once()
        self.assertEqual(published.call_args.args[1], branch)

    def test_failed_checks_never_publish_even_on_continue(self):
        self.store.execute("UPDATE projects SET publish_branch=?, verify_json=? WHERE id=?",
                           ("lp-autodev/012345abcdef", json.dumps([["python","-c","raise SystemExit(1)"]]),self.pid))
        engine = FakeEngine([decision("continue", "New feature")])
        with patch("lp_autodev.supervisor.publish_verified") as published:
            Supervisor(self.store,engine,self.mailer).step(self.pid)
        published.assert_not_called()
        self.assertIn("Fix the failing", self.store.tasks(self.pid)[1]["prompt"])

    def test_failed_worker_requires_review_and_notifies_owner(self):
        engine=FakeEngine(execution_complete=False)
        msg=Supervisor(self.store,engine,self.mailer).step(self.pid)
        self.assertIn("did not finish",msg)
        self.assertEqual(self.store.project(self.pid)["state"],"needs_review")
        self.assertEqual(self.store.tasks(self.pid)[0]["status"],"paused_interrupted")
        self.assertEqual(self.store.manual_actions()[0]["title"],"Incomplete AI task")

    def test_invalid_review_requires_attention_instead_of_silent_idle(self):
        engine=FakeEngine([{"decision":"complete", "summary":"Verified","next_prompt":"",
                           "manual_title":"","manual_instructions":"", "evidence":[],"risks":[]}])
        msg=Supervisor(self.store,engine,self.mailer).step(self.pid)
        self.assertIn("Review failed",msg)
        self.assertEqual(self.store.project(self.pid)["state"],"needs_review")
        self.assertEqual(self.store.manual_actions()[0]["title"],"AI review failed")

    def test_crash_recovery_never_assumes_turn_completed(self):
        tid=self.store.tasks(self.pid)[0]["id"]
        self.store.set_task(tid,"running")
        self.store.recover_interrupted()
        self.assertEqual(self.store.task(tid)["status"],"paused_interrupted")

    def test_cycle_budget_stops_unbounded_loop(self):
        self.store.execute("UPDATE projects SET max_cycles=1,cycles=1 WHERE id=?",(self.pid,))
        engine=FakeEngine([])
        msg=Supervisor(self.store,engine,self.mailer).step(self.pid)
        self.assertIn("budget",msg)
        self.assertEqual(engine.executions,0)
        self.assertEqual(self.store.project(self.pid)["state"],"needs_review")


if __name__=="__main__":
    unittest.main()
