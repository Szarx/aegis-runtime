"""Explicit single-host durable telemetry, with at-least-once delivery only."""
import hashlib
import os
from pathlib import Path
import sqlite3
from threading import Condition, Thread
from time import monotonic
from urllib.error import HTTPError
from urllib.request import Request, build_opener, ProxyHandler

from .batch import BoundedSpanProcessor
from ..health import NoRedirect
from ..tracing.semantics import validate_timeout


class DurableSpanProcessor(BoundedSpanProcessor):
    def __init__(self, directory, endpoint, headers, timeout, capacity, byte_limit, service):
        if type(byte_limit) is not int or not 65536 <= byte_limit <= 1024**3:
            raise ValueError('durable_max_bytes must be 65536..1073741824')
        if type(capacity) is not int or not 1 <= capacity <= 100000:
            raise ValueError('durable queue capacity must be 1..100000')
        from opentelemetry.exporter.otlp.proto.common.trace_encoder import encode_spans
        from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceResponse
        self._encode, self._response = encode_spans, ExportTraceServiceResponse
        self._endpoint, self._headers, self._timeout = endpoint, dict(headers or {}), timeout/1000
        path=Path(directory).absolute()
        if any(p.is_symlink() for p in (path,*path.parents)):
            raise ValueError('durable directory cannot contain symlinks')
        path.mkdir(parents=True,exist_ok=True,mode=0o700)
        if (path/'owner.lock').is_symlink() or (path/'queue.sqlite3').is_symlink():
            raise ValueError('durable files cannot be symlinks')
        self._owner=open(path/'owner.lock','a+b')
        self._db=None
        try:
            self._owner.seek(0);self._owner.write(b'0');self._owner.flush();self._owner.seek(0)
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(self._owner.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(self._owner.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
            self._db=sqlite3.connect(path/'queue.sqlite3',timeout=0.1,check_same_thread=False)
            self._db.execute('PRAGMA journal_mode=DELETE');self._db.execute('PRAGMA synchronous=FULL')
            # Bounded physical main DB; transient rollback journal can add another DB-sized file.
            pages=max(64,(byte_limit*2+262144)//4096)
            self._db.execute(f'PRAGMA max_page_count={pages}')
            if self._db.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError()
            self._db.execute('CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY,value TEXT NOT NULL)')
            binding=hashlib.sha256((service+'\0'+endpoint).encode()).hexdigest()
            existing=dict(self._db.execute('SELECT key,value FROM metadata'))
            if existing and existing!={'schema':'1','binding':binding}:raise ValueError()
            self._db.executemany('INSERT OR IGNORE INTO metadata VALUES (?,?)',[('schema','1'),('binding',binding)])
            self._db.execute('CREATE TABLE IF NOT EXISTS queue (id INTEGER PRIMARY KEY AUTOINCREMENT,payload BLOB NOT NULL,digest TEXT NOT NULL)')
            self._db.commit()
            count,size=self._db.execute('SELECT count(*),coalesce(sum(length(payload)),0) FROM queue').fetchone()
            if count>capacity or size>byte_limit:raise ValueError()
        except Exception:
            if self._db:self._db.close()
            self._owner.close()
            raise ValueError('Durable queue unavailable, locked, incompatible or corrupt; preserve directory for inspection') from None
        self._condition=Condition();self._capacity=capacity;self._byte_limit=byte_limit
        self._pending=count;self._bytes=size;self._submitted=count;self._recovered=count
        self._exported=self._dropped=self._export_failures=self._write_failures=0
        self._active={};self._active_count=0;self._closing=False;self._paused=False
        self._last_error='none';self._next_retry=0.;self._attempt=0
        self._worker=Thread(target=self._run,name='aegis-durable-export',daemon=True);self._worker.start()

    def on_end(self,span):
        with self._condition:
            self._active_count=max(0,self._active_count-1);self._active.pop(span.context.span_id,None)
            if self._closing:
                self._dropped+=1;return
            try:
                payload=self._encode([span]).SerializeToString()
                if self._pending>=self._capacity or self._bytes+len(payload)>self._byte_limit:
                    self._dropped+=1;self._last_error='capacity';return
                self._db.execute('INSERT INTO queue(payload,digest) VALUES (?,?)',[payload,hashlib.sha256(payload).hexdigest()]);self._db.commit()
                self._pending+=1;self._bytes+=len(payload);self._submitted+=1
            except Exception:
                try:self._db.rollback()
                except Exception:pass
                self._write_failures+=1;self._dropped+=1;self._last_error='storage'
            self._condition.notify_all()

    def _send(self,payload):
        try:
            request=Request(self._endpoint,data=payload,headers={**self._headers,'Content-Type':'application/x-protobuf'})
            with build_opener(ProxyHandler({}),NoRedirect()).open(request,timeout=self._timeout) as response:
                if response.status!=200:return 'protocol'
                raw=response.read(65537)
                if len(raw)>65536:return 'protocol'
                result=self._response();result.ParseFromString(raw)
                if result.HasField('partial_success') and (result.partial_success.rejected_spans or result.partial_success.error_message):return 'rejected'
                return 'none'
        except HTTPError as error:
            code=error.code;error.close()
            if code in (401,403):return 'authentication'
            return 'network' if code in (408,429) or code>=500 else 'protocol'
        except (OSError,TimeoutError):return 'network'
        except Exception:return 'protocol'

    def _run(self):
        try:
            while True:
                with self._condition:
                    while not self._closing and (not self._pending or self._paused or monotonic()<self._next_retry):
                        self._condition.wait(max(.05,self._next_retry-monotonic()) if self._pending and not self._paused else None)
                    if self._closing:break
                    try:row=self._db.execute('SELECT id,payload,digest FROM queue ORDER BY id LIMIT 1').fetchone()
                    except Exception:
                        self._last_error='storage';self._paused=True;self._condition.notify_all();continue
                    if row is None or hashlib.sha256(row[1]).hexdigest()!=row[2]:
                        self._last_error='corrupt';self._paused=True;self._condition.notify_all();continue
                error=self._send(row[1])
                with self._condition:
                    if error=='none':
                        try:
                            self._db.execute('DELETE FROM queue WHERE id=?',[row[0]]);self._db.commit()
                            self._pending-=1;self._bytes-=len(row[1]);self._exported+=1
                            self._attempt=0;self._next_retry=0;self._last_error='none'
                        except Exception:
                            try:self._db.rollback()
                            except Exception:pass
                            self._last_error='storage';self._paused=True
                    else:
                        self._export_failures+=1;self._last_error=error;self._attempt+=1
                        self._paused=error!='network'
                        self._next_retry=monotonic()+min(30,2**min(self._attempt-1,5))
                    self._condition.notify_all()
        finally:
            with self._condition:
                self._db.close();self._owner.close();self._condition.notify_all()

    def force_flush(self,timeout_millis=5000):
        validate_timeout(timeout_millis);deadline=monotonic()+timeout_millis/1000
        with self._condition:
            self._condition.notify_all()
            while self._pending and not self._closing:
                if self._paused:return False
                remaining=deadline-monotonic()
                if remaining<=0:return False
                self._condition.wait(remaining)
            return self._pending==0 and not self._dropped and not self._write_failures

    def close(self,timeout_millis):
        validate_timeout(timeout_millis)
        with self._condition:self._closing=True;self._condition.notify_all()
        self._worker.join(timeout_millis/1000)
        with self._condition:return not self._worker.is_alive() and self._pending==0 and not self._dropped and not self._write_failures

    def diagnostics(self):
        with self._condition:
            return dict(accepted_spans=self._submitted,exported_spans=self._exported,failed_spans=0,
                        dropped_spans=self._dropped,pending_spans=self._pending,export_failures=self._export_failures)

    def delivery_diagnostics(self):
        with self._condition:
            return dict(mode='durable',pending=self._pending,pending_bytes=self._bytes,capacity=self._capacity,
                        max_bytes=self._byte_limit,recovered=self._recovered,write_failures=self._write_failures,
                        paused=self._paused,last_error=self._last_error,
                        retry_after_ms=max(0,round((self._next_retry-monotonic())*1000)) if not self._paused else 0)
