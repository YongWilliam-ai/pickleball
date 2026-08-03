"""Text-only Qwen candidate planning, validation, and selection."""
from __future__ import annotations
import argparse, csv, hashlib, json, os, re, sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from openai import OpenAI
from dotenv import load_dotenv

PROMPT_VERSION="zh_hk_commentary_v2"
SEEDS=(2026072801,2026072802,2026072803)
FORBIDDEN=("actor_for_unattributed_key_event","key_event_order","court_zone","landing_point","speed","player_intent","error_cause")
STYLE={"style1":"快節奏現場感：以安全節奏和結果收束，不加情緒或新事實。","style2":"沉穩逐球旁述：每句一個已確認事實，克制清楚。","style3":"專業觀察：以術語整理已確認資料，不作教學或戰術推斷。"}
SYSTEM="""你係香港粵語匹克球現場評述員。只將 CONFIRMED PLAN 的資料寫成一行自然繁體粵語。key_events 無演員亦無先後；不得推斷演員、次序、因果、落點、球速、意圖或失誤原因。結果及比分靠近結尾。只輸出 JSON：{\"zh\":\"...\"}。"""

def surname(name: str)->str: return str(name).strip().split()[-1].title() if name else None
def limits(duration:float)->tuple[int,int]:
    mx=min(max(round(max(duration*.78,.5)*5.2),8),round(duration*5.2)); return (min(max(round(mx*.88),6),mx),mx)
def build_plan(ev:dict,duration:float,style_id:str,evidence:dict|None=None)->dict:
    state=ev.get("state_after") or {}; players=state.get("players") or {}; meta=ev.get("meta") or {}; target,mx=limits(duration)
    server_side=state.get("server_side"); server=surname(players.get("p1" if server_side==1 else "p2" if server_side==2 else ""))
    winner=surname(players.get("p1" if meta.get("point_winner")==1 else "p2" if meta.get("point_winner")==2 else ""))
    rhythm="sustained_rally" if "sustained_rally" in ((evidence or {}).get("confirmed_fact_ids") or []) else None
    confirmed={"server":server,"result_type":ev.get("event"),"point_winner":winner,"score_after":state.get("current_game_points") if ev.get("event")!="side_out" else None,"next_server":server if ev.get("event")=="side_out" else None,"rhythm":rhythm,"key_events":list(ev.get("key_events") or [])}
    slots=["server_or_neutral_open"]+(["safe_rally_rhythm"] if rhythm else [])+(["neutral_key_action"] if confirmed["key_events"] else [])+["result_payoff"]
    return {"schema_version":1,"event_id":ev.get("event_id"),"style_id":style_id,"language":"zh-HK","duration_sec":round(duration,2),"target_chars":target,"max_chars":mx,"confirmed":confirmed,"content_slots":slots,"forbidden_inferences":list(FORBIDDEN)}
def validate_candidate(raw:str,plan:dict,finish_reason:str="stop")->dict:
    failures=[]
    try: obj=json.loads(raw); text=str(obj["zh"]).strip()
    except Exception: return {"hard_gate_pass":False,"failures":["INVALID_JSON"],"text":"","rubric":{}}
    if not text: failures.append("EMPTY")
    if finish_reason=="length": failures.append("TRUNCATED")
    if len(text)>plan["max_chars"]: failures.append("OVER_LENGTH")
    if re.search(r"[\[\]#*]|😀|😂",text): failures.append("TTS_HOSTILE")
    if re.search(r"\b(中段|之後|先後|一路累積到|逼到|迫使)\b",text): failures.append("FACT_ORDER")
    names=[x for x in (plan["confirmed"]["server"],plan["confirmed"]["point_winner"]) if x]
    if any(n in text for n in names) and plan["confirmed"]["key_events"]: 
        if re.search(r"(?:Waters|Fahey).{0,6}(?:平抽|截擊|封擋|失誤|高吊|放短|扣殺)",text): failures.append("ACTOR_INVENTED")
    if not plan["confirmed"]["rhythm"] and "連續來回" in text: failures.append("RHYTHM_INVENTED")
    score=plan["confirmed"]["score_after"]
    if score:
        numerals="零一二三四五六七八九十"
        p1,p2=int(score.get("p1",0)),int(score.get("p2",0))
        allowed=(f"{p1}比{p2}", f"{numerals[p1]}比{numerals[p2]}") if p1 < 11 and p2 < 11 else (f"{p1}比{p2}",)
        if not any(value in text for value in allowed): failures.append("WRONG_SCORE")
    rubric={"evidence_fidelity":2 if not failures else 0,"hk_cantonese":2 if any(x in text for x in ("呢","來回","發球","領先")) else 1,"safe_richness":2 if len(plan["content_slots"])<=2 or (plan["confirmed"]["rhythm"] and "連續來回" in text) else 1,"style_distinction":1,"tts_rhythm":2 if len(text)<=plan["max_chars"] else 0}
    return {"hard_gate_pass":not failures,"failures":failures,"text":text,"rubric":rubric}
def select_candidate(candidates:list[dict],plan:dict)->int|None:
    ranked=[]
    for i,c in enumerate(candidates):
        v=validate_candidate(c.get("text",""),plan,c.get("finish_reason","stop")); c.update(v); c["selected"]=False
        if v["hard_gate_pass"] and v["rubric"]["evidence_fidelity"]==2: ranked.append((sum(v["rubric"].values()),-i,i))
    return max(ranked)[2] if ranked else None
def main():
 p=argparse.ArgumentParser(); p.add_argument('--events-file',required=True);p.add_argument('--evidence-file',required=True);p.add_argument('--output-dir',required=True);p.add_argument('--event-ids',nargs='+',type=int,default=[0,1,5]);p.add_argument('--styles',nargs='+',default=['style1','style2','style3']); args=p.parse_args()
 load_dotenv(Path(__file__).with_name('.env'))
 events=json.loads(Path(args.events_file).read_text(encoding='utf8'))['events']; evidence={x['event_id']:x for x in json.loads(Path(args.evidence_file).read_text(encoding='utf8'))['events']}; out=Path(args.output_dir)
 key=os.getenv('NEW_API_COMMENTARY_KEY') or os.getenv('DASHSCOPE_API_KEY'); base=os.getenv('NEW_API_COMMENTARY_BASE_URL') or os.getenv('DASHSCOPE_COMPATIBLE_BASE_URL') or os.getenv('DASHSCOPE_BASE_URL'); model=os.getenv('NEW_API_COMMENTARY_MODEL') or os.getenv('DASHSCOPE_TEXT_MODEL') or os.getenv('DASHSCOPE_MODEL')
 if not key or not base or not model: raise RuntimeError('Qwen configuration is incomplete; API key was not inspected or printed.')
 out.mkdir(parents=True,exist_ok=False)
 client=OpenAI(api_key=key,base_url=base); plans=[]; candidates=[]
 for ev in events:
  if ev.get('event_id') not in args.event_ids: continue
  duration=float(ev['event_end_timestamp'])-float(ev['event_start_timestamp'])
  for style in args.styles:
   plan=build_plan(ev,duration,style,evidence.get(ev.get('event_id')));plans.append(plan); one=[]
   for idx,seed in enumerate(SEEDS):
    response=client.chat.completions.create(model=model,messages=[{'role':'system','content':SYSTEM},{'role':'user','content':'CONFIRMED PLAN JSON:\n'+json.dumps(plan,ensure_ascii=False)+'\nSTYLE:\n'+STYLE[style]}],temperature=.45,seed=seed,response_format={'type':'json_object'},max_completion_tokens=160)
    c={'prompt_version':PROMPT_VERSION,'plan_schema_version':1,'event_id':plan['event_id'],'style_id':style,'candidate_index':idx,'model_requested':model,'model_returned':response.model,'temperature':.45,'top_p':None,'seed':seed,'response_id':response.id,'created':response.created,'finish_reason':response.choices[0].finish_reason,'usage':response.usage.model_dump() if response.usage else {},'text':response.choices[0].message.content or ''};one.append(c);candidates.append(c)
   winner=select_candidate(one,plan)
   if winner is None: raise RuntimeError(f'No safe candidate for event {plan["event_id"]}/{style}')
   one[winner]['selected']=True
 (out/'commentary_plans.json').write_text(json.dumps(plans,ensure_ascii=False,indent=2),encoding='utf8');(out/'commentary_candidates.json').write_text(json.dumps(candidates,ensure_ascii=False,indent=2),encoding='utf8')
 with (out/'commentary_selection.csv').open('w',encoding='utf-8-sig',newline='') as f:
  w=csv.DictWriter(f,fieldnames=['event_id','style_id','candidate_index','selected','hard_gate_pass','failures','text']);w.writeheader();[w.writerow({k:(json.dumps(c[k],ensure_ascii=False) if isinstance(c.get(k),(list,dict)) else c.get(k)) for k in w.fieldnames}) for c in candidates]
 print(f'[ok] {len(candidates)} candidates; {sum(c.get("selected",False) for c in candidates)} selected: {out}')
if __name__=='__main__': main()
