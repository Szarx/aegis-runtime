"""Synthetic agent; recovery replays telemetry only, never the business function."""
import argparse,json,os
import aegis

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--endpoint',default='http://127.0.0.1:8000/v1/traces')
    parser.add_argument('--queue',default='artifacts/durable-delivery/queue')
    parser.add_argument('--recover-only',action='store_true')
    parser.add_argument('--health-endpoint')
    parser.add_argument('--count',type=int,default=3)
    args=parser.parse_args()
    if not 1<=args.count<=200:parser.error('count must be 1..200')
    headers={'Authorization':'Bearer '+os.environ['AEGIS_API_TOKEN']} if os.environ.get('AEGIS_API_TOKEN') else {}
    try:sdk=aegis.init('durable-delivery-example',endpoint=args.endpoint,headers=headers,durable_path=args.queue)
    except (ValueError,RuntimeError,OSError):
        print(json.dumps(dict(status='blocked',reason='Check OTLP dependency, queue ownership, service/target binding and database health. Preserve existing files.')));return 2
    calls=0
    @aegis.observe
    def synthetic():
        nonlocal calls
        calls+=1;return 42
    try:
        if args.health_endpoint:sdk.start_health_reporting(args.health_endpoint,token=os.environ.get('AEGIS_API_TOKEN'),interval_seconds=1)
        if not args.recover_only:
            for _ in range(args.count):assert synthetic()==42
        flushed=sdk.flush(5000)
    finally:closed=sdk.shutdown()
    print(json.dumps(dict(status='drained' if flushed and closed else 'inspect_diagnostics',business_calls=calls,
                          flush=flushed,shutdown=closed,delivery=sdk.delivery_diagnostics(),diagnostics=sdk.diagnostics(),provider_requests=0)))
    return 0 if flushed and closed else 1

if __name__=='__main__':raise SystemExit(main())
