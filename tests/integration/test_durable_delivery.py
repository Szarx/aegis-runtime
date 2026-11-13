import os,json,subprocess,sys,tempfile,threading,time,unittest,uuid
from pathlib import Path
import psycopg
from psycopg import sql
from fastapi.responses import Response
from aegis_collector.api import create_app
from aegis_collector.storage import PostgresSpanStore
from tests.fixtures.live_server import LiveServer
import aegis

DATABASE=os.environ.get('AEGIS_TEST_DATABASE_URL')
@unittest.skipUnless(DATABASE,'dedicated PostgreSQL required')
class DurablePostgres(unittest.TestCase):
    def test_killed_process_lost_ack_restart_and_database_deduplication(self):
        schema='test_durable_delivery_'+uuid.uuid4().hex;store=PostgresSpanStore(DATABASE,schema);store.migrate()
        lose=[True];committed=threading.Event();app=create_app(store,api_token='synthetic-trace')
        @app.middleware('http')
        async def lost_ack(request,call_next):
            result=await call_next(request)
            if request.url.path=='/v1/traces' and result.status_code==200 and lose[0]:
                committed.set();return Response(status_code=503)
            return result
        live=LiveServer(app).start();child=None;temporary=None
        try:
            temporary=tempfile.TemporaryDirectory();directory=temporary.name
            if True:
                code="""import aegis,sys,time
s=aegis.init('synthetic-crash',endpoint=sys.argv[1],durable_path=sys.argv[2],headers={'Authorization':'Bearer synthetic-trace'},export_timeout_millis=200)
@aegis.observe
def synthetic():return 1
synthetic()
print('persisted',flush=True)
time.sleep(60)
"""
                child=subprocess.Popen([sys.executable,'-c',code,live.endpoint+'/v1/traces',directory],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
                self.assertTrue(committed.wait(10));self.assertEqual(store.list_traces()['total'],1)
                child.kill();child.communicate(timeout=10);child=None
                lose[0]=False
                sdk=aegis.init('synthetic-crash',endpoint=live.endpoint+'/v1/traces',durable_path=directory,headers={'Authorization':'Bearer synthetic-trace'},export_timeout_millis=200)
                self.assertEqual(sdk.delivery_diagnostics()['recovered'],1)
                self.assertTrue(sdk.flush(5000));self.assertEqual(store.list_traces()['total'],1)
                self.assertEqual(store.list_traces()['items'][0]['span_count'],1)
                self.assertEqual(sdk.diagnostics()['exported_spans'],1);sdk.shutdown()
        finally:
            aegis.shutdown()
            if child:child.kill();child.communicate(timeout=10)
            if temporary:temporary.cleanup()
            live.close()
            with psycopg.connect(DATABASE) as db:db.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))
