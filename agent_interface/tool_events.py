"""Bounded, redacted tool receipts and per-execution timeline reconstruction."""
import json,time
SENSITIVE=('password','secret','token','authorization','api_key','apikey','credential')
def safe(value,depth=0):
    if depth>5:return '[nested value omitted]'
    if isinstance(value,dict):return {str(k):('[redacted]' if any(s in str(k).lower() for s in SENSITIVE) else safe(v,depth+1)) for k,v in list(value.items())[:100]}
    if isinstance(value,(list,tuple)):return [safe(v,depth+1) for v in value[:100]]
    if isinstance(value,str):
        try:
            parsed=json.loads(value)
            if isinstance(parsed,(dict,list)):return safe(parsed,depth+1)
        except (ValueError,TypeError):pass
        return value[:8000]+('… [truncated]' if len(value)>8000 else '')
    if value is None or isinstance(value,(bool,int,float)):return value
    return str(value)[:1000]

def failed(result):
    if isinstance(result,str):
        try:result=json.loads(result)
        except ValueError:return False
    return isinstance(result,dict) and bool(result.get('isError') or result.get('error'))

def timeline(events,job_status='running'):
    calls=[];by_id={}
    for event in events:
        kind=event.get('type')
        if kind not in ('tool_start','tool_complete'):continue
        name=event.get('name','Unknown tool').replace('mcp__cuphoton__','')
        key=str(event.get('call_id') or '')
        call=by_id.get(key) if key else next((c for c in reversed(calls) if c['name']==name and c['status']=='running'),None)
        if kind=='tool_start' or call is None:
            call={'id':key or 'legacy-'+str(len(calls)),'name':name,'started':event['time'],'status':'running','arguments':event.get('arguments',{})};calls.append(call);by_id[call['id']]=call
        if kind=='tool_complete':call.update(status=event.get('status','complete'),finished=event['time'],result=event.get('result','Result not recorded for this earlier execution'))
    for call in calls:
        if call['status']=='running' and job_status!='running':call['status']='interrupted'
        call['elapsed_seconds']=round(max(0,call.get('finished',time.time())-call['started']),2) if call['status']!='interrupted' else None
    return calls
