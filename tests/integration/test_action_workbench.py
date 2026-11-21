from concurrent.futures import ThreadPoolExecutor
import json, os, unittest, uuid
from urllib.request import Request,urlopen
from urllib.error import HTTPError
import psycopg
from psycopg import sql
from aegis_collector.api import create_app
from aegis_collector.storage import PostgresSpanStore
from tests.fixtures.live_server import LiveServer
from tests.fixtures.migrations import remove_maintenance
from tests.fixtures.reviewed import payload

DATABASE=os.environ.get('AEGIS_TEST_DATABASE_URL')

@unittest.skipUnless(DATABASE,'dedicated PostgreSQL required')
class ActionWorkbenchPostgres(unittest.TestCase):
    def setUp(self):
        self.schema='test_workbench_'+uuid.uuid4().hex
        self.store=PostgresSpanStore(DATABASE,self.schema);self.store.migrate()
        self.live=LiveServer(create_app(self.store,api_token='synthetic-trace',approval_request_token='synthetic-producer',approval_review_token='synthetic-reviewer',approval_execution_token='synthetic-executor')).start()
        self.action='1'*32;self.data=payload(self.action);self.store.create_reviewed(self.data)
    def tearDown(self):
        self.live.close()
        with psycopg.connect(DATABASE) as c:c.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(self.schema)))
    def request(self,path='',body=None,token='synthetic-reviewer',status=200):
        try:
            with urlopen(Request(self.live.endpoint+'/api/v1/reviewed-actions/workbench'+path,data=json.dumps(body).encode() if body is not None else None,headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'}),timeout=10) as r:
                self.assertEqual(r.status,status);self.assertEqual(r.headers['Cache-Control'],'no-store');return json.load(r)
        except HTTPError as e:
            self.assertEqual(e.code,status);return json.load(e)
    def record(self,revision=0,conclusion='inconclusive',request_id=None):
        return dict(expected_revision=revision,conclusion=conclusion,request_id=request_id or uuid.uuid4().hex,evidence='Synthetic business system independently checked')
    def test_roles_strict_input_and_metadata_only_global_filters(self):
        for token in ('synthetic-trace','synthetic-producer','synthetic-executor',''):
            self.request(token=token,status=401);self.request('/'+self.action+'/reconciliations',self.record(),token,status=401)
        for query in ('?action_id='+'0'*32,'?offset=10001','?execution_state=unknown','?subject=a%2A'):
            self.request(query,status=400)
        raw=self.request();self.assertEqual(raw['total'],1)
        self.assertNotIn('review_arguments',str(raw));self.assertNotIn('arguments_hmac',str(raw))
        self.assertEqual(self.request('?subject=missing')['total'],0)
        for i in range(2,24):self.store.create_reviewed(payload(f'{i:032x}'))
        self.assertEqual(self.request('?offset=20')['total'],23)
        self.assertEqual(self.request('?action_id='+self.action)['items'][0]['action_id'],self.action)
        for data in ({**self.record(),'expected_revision':True},{**self.record(),'evidence':'bad\nline'},{**self.record(),'extra':'private'},{**self.record(),'evidence':'short'}):
            self.request('/'+self.action+'/reconciliations',data,status=400)
        self.request('/'+'f'*32,status=404)
    def test_append_idempotence_concurrent_writes_and_restart(self):
        body=self.record();path='/'+self.action+'/reconciliations'
        original=self.request(path,body);self.assertEqual(original['revision'],1)
        self.assertEqual(self.request(path,body),original)
        self.request(path,{**body,'evidence':'changed synthetic evidence'},status=409)
        def write(_):
            try:self.store.reconcile_action(self.action,self.record(1), 'local-reviewer');return 'saved'
            except Exception as e:return type(e).__name__
        with ThreadPoolExecutor(2) as pool:results=list(pool.map(write,range(2)))
        self.assertCountEqual(results,['saved','ApprovalConflict'])
        reopened=PostgresSpanStore(DATABASE,self.schema);reopened.migrate()
        detail=reopened.action_evidence(self.action);self.assertEqual(detail['revision'],2)
        self.assertEqual(detail['action']['execution_state'],'available');self.assertFalse(detail['conflict'])
    def test_unknown_late_receipt_conflicts_never_release_claim(self):
        from aegis_collector.storage.approvals import ApprovalConflict
        self.store.decide_reviewed(self.action,'approved',self.data['review_digest'],'local-reviewer')
        claim={key:self.data[key] for key in ('subject','tool','permission','policy_revision','policy_digest','arguments_hmac','tool_revision','review_digest','summary','ttl_seconds')};claim['claim_id']='a'*32
        self.store.claim_reviewed(self.action,claim,'local-executor')
        self.request('/'+self.action+'/reconciliations',self.record(conclusion='verified_failed'))
        self.assertEqual(self.request('/'+self.action)['action']['execution_state'],'claimed')
        with self.assertRaises(ApprovalConflict):self.store.claim_reviewed(self.action,claim,'local-executor')
        self.store.complete_reviewed(self.action,claim['claim_id'],'completed','local-executor')
        detail=self.request('/'+self.action);self.assertTrue(detail['conflict']);self.assertEqual(detail['action']['execution_state'],'completed')
        self.assertEqual(len(detail['history']),1)
        with self.assertRaises(ApprovalConflict):self.store.claim_reviewed(self.action,claim,'local-executor')
    def test_cross_trace_telemetry_bounded_sorted_and_no_payload_disclosure(self):
        from aegis_collector.ingestion.otlp import decode
        # Use a real governed SDK span to obtain the production mapping.
        import aegis
        from aegis_runtime import Runtime
        from tests.fixtures.reviewed import policy
        from pathlib import Path
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            sdk=aegis.init('synthetic-workbench',output_path=Path(folder)/'trace.jsonl')
            governed=Runtime(policy=policy(),subject='demo-agent').tool(name='write',permission='records.write')(lambda:None)
            governed();aegis.flush();aegis.shutdown()
            span=json.loads((Path(folder)/'trace.jsonl').read_text().splitlines()[-1])
        with self.store.connection() as c:
            from psycopg.types.json import Jsonb
            attrs=span['attributes'];attrs['aegis.action.id']=self.action;attrs['synthetic.private']='must not disclose'
            for i in range(101):
                c.execute(sql.SQL("INSERT INTO {} (trace_id,span_id,parent_span_id,name,operation,kind,status,service_name,agent_name,start_time_ns,end_time_ns,resource,scope,attributes,events,resource_schema_url,scope_schema_url) VALUES (%s,%s,NULL,'synthetic','execute_tool','INTERNAL','UNSET','synthetic',NULL,%s,%s,%s,%s,%s,%s,'','')").format(self.store._table),[f'{i+1:032x}',f'{i+1:016x}',i+1,i+1,Jsonb({}),Jsonb({}),Jsonb(attrs),Jsonb([])])
        detail=self.request('/'+self.action);self.assertTrue(detail['events_truncated']);self.assertEqual(len(detail['events']),100)
        self.assertEqual(detail['events'][0]['started_ns'],'1');self.assertNotIn('must not disclose',str(detail));self.assertEqual(detail['events'][0]['effect'],'allow')

    def test_schema4_upgrade_preserves_consumed_claim_and_accepts_history(self):
        self.store.decide_reviewed(self.action,'approved',self.data['review_digest'],'local-reviewer')
        claim={key:self.data[key] for key in ('subject','tool','permission','policy_revision','policy_digest','arguments_hmac','tool_revision','review_digest','summary','ttl_seconds')};claim['claim_id']='c'*32
        before=self.store.claim_reviewed(self.action,claim,'local-executor')
        with self.store.connection() as c:
            remove_maintenance(c, self.schema)
            c.execute(sql.SQL('DROP TABLE {}.action_reconciliations').format(sql.Identifier(self.schema)))
            c.execute(sql.SQL('DROP INDEX {}.spans_action_evidence_idx').format(sql.Identifier(self.schema)))
            c.execute(sql.SQL('DELETE FROM {}.schema_version WHERE version=5').format(sql.Identifier(self.schema)))
        from aegis_collector.storage import StorageError
        with self.assertRaises(StorageError):self.store.ping()
        self.store.migrate();self.store.migrate();self.store.ping()
        detail=self.request('/'+self.action)
        self.assertEqual(detail['action']['claimed_at'],before['claimed_at'].isoformat())
        self.assertEqual(detail['action']['execution_state'],'claimed')
        self.request('/'+self.action+'/reconciliations',self.record())
        self.assertEqual(self.request('/'+self.action)['revision'],1)
