from __future__ import annotations
import sys, unittest
from pathlib import Path
CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE))
from commentary_optimization import build_plan, validate_candidate, select_candidate

def event(event_id=1, kind="score", keys=None):
    return {"event_id":event_id,"event":kind,"event_start_timestamp":0,"event_end_timestamp":10.73,
      "key_events":keys or ["volley","forced_error"],"state_after":{"players":{"p1":"ANNA LEIGH WATERS","p2":"KATE FAHEY"},"current_game_points":{"p1":1,"p2":0},"server_side":1},"meta":{"point_winner":1}}

class CommentaryOptimizationTests(unittest.TestCase):
    def test_plan_keeps_unordered_actions_and_safe_rhythm_only(self):
        p=build_plan(event(),10.73,"style1",{"confirmed_fact_ids":["sustained_rally"]})
        self.assertEqual(p["confirmed"]["key_events"],["volley","forced_error"])
        self.assertEqual(p["confirmed"]["rhythm"],"sustained_rally")
        self.assertIn("key_event_order",p["forbidden_inferences"])
    def test_no_rhythm_is_omitted(self):
        self.assertNotIn("safe_rally_rhythm",build_plan(event(5,keys=["unforced_error"]),4.8,"style1",{})["content_slots"])
    def test_rejects_invalid_json_actor_order_overlength_and_truncation(self):
        p=build_plan(event(),10.73,"style1",{})
        for raw,reason in [("not json","INVALID_JSON"),("{\"zh\":\"Waters 先截擊，Fahey失誤，Waters領先一比零。\"}","ACTOR_INVENTED"),("{\"zh\":\""+"好"*80+"\"}","OVER_LENGTH")]:
            self.assertIn(reason,validate_candidate(raw,p,"stop")["failures"])
        self.assertIn("TRUNCATED",validate_candidate('{"zh":"Waters領先一比零。"}',p,"length")["failures"])
    def test_failed_candidate_is_not_selected(self):
        p=build_plan(event(),10.73,"style2",{})
        bad={"text":"{\"zh\":\"Waters先截擊，Fahey失誤，Waters領先一比零。\"}","finish_reason":"stop"}
        good={"text":"{\"zh\":\"Waters發球，來回出現截擊同受壓失誤，Waters領先一比零。\"}","finish_reason":"stop"}
        self.assertEqual(select_candidate([bad,good],p),1)
