import hashlib
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
import sqlite3,tempfile,threading,time,unittest
import aegis
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceResponse

class DurableDelivery(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name)/'queue';self.mode='network';self.calls=[]
        owner=self
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                owner.calls.append(self.rfile.read(int(self.headers['Content-Length'])))
                code={'network':503,'authentication':401}.get(owner.mode,200)
                response=ExportTraceServiceResponse()
                if owner.mode=='rejected':response.partial_success.rejected_spans=1
                self.send_response(code);self.end_headers()
                self.wfile.write(b'not-protobuf' if owner.mode=='protocol' else response.SerializeToString())
            def log_message(self,*args):pass
        self.server=ThreadingHTTPServer(('127.0.0.1',0),Handler);self.worker=threading.Thread(target=self.server.serve_forever,daemon=True);self.worker.start()
        self.endpoint=f'http://127.0.0.1:{self.server.server_port}/v1/traces'
    def tearDown(self):
        aegis.shutdown();self.server.shutdown();self.server.server_close();self.worker.join();self.tmp.cleanup()
    def sdk(self,**changes):return aegis.init('synthetic-durable',endpoint=self.endpoint,durable_path=self.path,export_timeout_millis=200,**changes)
    def wait(self,predicate):
        deadline=time.monotonic()+5
        while not predicate() and time.monotonic()<deadline:time.sleep(.01)
        self.assertTrue(predicate())
    def test_network_recovery_confirms_original_payload_and_flush_recovers(self):
        sdk=self.sdk();sdk.tracer.start_span('synthetic').end()
        self.wait(lambda:sdk.delivery_diagnostics()['last_error']=='network')
        self.assertFalse(sdk.flush(10));self.mode='success'
        self.assertTrue(sdk.flush(5000));self.assertGreaterEqual(len(self.calls),2)
        self.assertEqual(self.calls[0],self.calls[-1]);self.assertEqual(sdk.diagnostics()['pending_spans'],0)
        self.assertGreater(sdk.diagnostics()['export_failures'],0)
    def test_bounded_capacity_restart_recovery_and_no_credentials_on_disk(self):
        sdk=self.sdk(max_queue_size=2,max_export_batch_size=1,headers={'Authorization':'Bearer synthetic-private-token'})
        for i in range(3):sdk.tracer.start_span('synthetic').end()
        self.assertEqual(sdk.diagnostics()['dropped_spans'],1);self.assertFalse(sdk.shutdown())
        self.assertNotIn(b'synthetic-private-token',(self.path/'queue.sqlite3').read_bytes())
        self.mode='success';sdk=self.sdk(max_queue_size=2,max_export_batch_size=1)
        self.assertEqual(sdk.delivery_diagnostics()['recovered'],2)
        self.assertTrue(sdk.flush(5000));self.assertTrue(sdk.shutdown())
    def test_authentication_partial_rejection_and_invalid_ack_pause_until_restart(self):
        for mode in ('authentication','rejected','protocol'):
            with self.subTest(mode=mode):
                self.mode=mode;sdk=self.sdk();sdk.tracer.start_span('synthetic').end()
                self.wait(lambda:sdk.delivery_diagnostics()['paused'])
                self.assertEqual(sdk.delivery_diagnostics()['last_error'],mode)
                calls=len(self.calls);time.sleep(.05);self.assertEqual(len(self.calls),calls)
                self.assertFalse(sdk.flush(10));self.assertFalse(sdk.shutdown())
                self.mode='success';sdk=self.sdk();self.assertTrue(sdk.flush(5000));sdk.shutdown()
    def test_exclusive_owner_binding_bad_database_and_default_mode_compatibility(self):
        from aegis.exporters.durable import DurableSpanProcessor
        sdk=self.sdk()
        with self.assertRaises(ValueError):DurableSpanProcessor(self.path,self.endpoint,{},100,1024,65536,'synthetic-durable')
        sdk.shutdown()
        with self.assertRaises(ValueError):aegis.init('different-service',endpoint=self.endpoint,durable_path=self.path)
        database=self.path/'queue.sqlite3';database.write_bytes(b'synthetic corrupt database')
        before=hashlib.sha256(database.read_bytes()).digest()
        with self.assertRaises(ValueError):self.sdk()
        self.assertEqual(hashlib.sha256(database.read_bytes()).digest(),before)
        with self.assertRaises(ValueError):aegis.init('synthetic',output_path=Path(self.tmp.name)/'trace.jsonl',durable_path=self.path)
        memory=aegis.init('synthetic',output_path=Path(self.tmp.name)/'trace.jsonl');self.assertEqual(memory.delivery_diagnostics(),{'mode':'memory'})
    def test_actual_sqlite_full_drops_without_raising_into_business(self):
        sdk=self.sdk();processor=sdk._processor
        with processor._condition:
            processor._paused=True
            pages=processor._db.execute('PRAGMA page_count').fetchone()[0]
            processor._db.execute(f'PRAGMA max_page_count={pages}')
        @aegis.observe
        def business():
            span=sdk.tracer.start_span('large',attributes={f'k{i}':'x'*256 for i in range(32)});span.end();return 42
        self.assertEqual(business(),42)
        self.assertGreater(sdk.delivery_diagnostics()['write_failures'],0)
        self.assertGreater(sdk.diagnostics()['dropped_spans'],0)
    def test_row_checksum_corruption_pauses_without_discarding(self):
        sdk=self.sdk();sdk.tracer.start_span('synthetic').end()
        self.wait(lambda:sdk.delivery_diagnostics()['last_error']=='network')
        with sqlite3.connect(self.path/'queue.sqlite3') as db:db.execute("UPDATE queue SET digest='invalid'")
        db.close()
        self.wait(lambda:sdk.delivery_diagnostics()['paused'])
        self.assertEqual(sdk.delivery_diagnostics()['last_error'],'corrupt');self.assertEqual(sdk.diagnostics()['pending_spans'],1)
