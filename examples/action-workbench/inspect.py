"""Read a synthetic action; explicitly opt in to an inconclusive synthetic note."""
import argparse,json,os,re,uuid
from urllib.parse import urlsplit
from urllib.request import Request,build_opener,ProxyHandler,HTTPRedirectHandler

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--base-url',default='http://127.0.0.1:8000');p.add_argument('--action-id',required=True)
    p.add_argument('--append-synthetic-note',action='store_true');args=p.parse_args()
    url=urlsplit(args.base_url)
    if url.scheme!='http' or url.hostname not in ('127.0.0.1','localhost','::1') or url.username or url.password or url.path or url.query or url.fragment or not re.fullmatch('[a-f0-9]{32}',args.action_id) or args.action_id=='0'*32:
        p.error('Explicit loopback base URL and nonzero action ID required.')
    token=os.environ.get('AEGIS_APPROVAL_REVIEW_TOKEN','')
    if not token:p.error('Set AEGIS_APPROVAL_REVIEW_TOKEN locally.')
    root=args.base_url+'/api/v1/reviewed-actions/workbench/'+args.action_id
    opener=build_opener(ProxyHandler({}),NoRedirect())
    def fetch(suffix='',data=None):
        with opener.open(Request(root+suffix,data=None if data is None else json.dumps(data).encode(),headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'}),timeout=5) as response:return json.load(response)
    try:
        result=fetch()
        if args.append_synthetic_note:
            fetch('/reconciliations',dict(request_id=uuid.uuid4().hex,expected_revision=result['revision'],conclusion='inconclusive',evidence='Synthetic demonstration only; no real business result verified'))
            result=fetch()
        print(json.dumps(dict(action_id=args.action_id,execution_state=result['action']['execution_state'],revision=result['revision'],conflict=result['conflict'],events=len(result['events']),events_truncated=result['events_truncated'])))
        return 0
    except Exception:
        print('Action request not confirmed. Refresh history before appending again; no automatic retry.');return 1

if __name__=='__main__':raise SystemExit(main())
