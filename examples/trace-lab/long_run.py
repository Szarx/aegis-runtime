"""Generate a 500-span search trace including slow work, repetition, retry and denial."""

import argparse
import os
from pathlib import Path
import re
import time

import aegis
from aegis_runtime import ActionDenied, Runtime


@aegis.tool(permission="index.read")
def lookup_partition(index):
    if 308 <= index <= 316:
        time.sleep(.003)
    if index == 312:
        time.sleep(.04)
        raise TimeoutError("Synthetic timeout")
    return index


@Runtime(subject="support").tool(permission="index.delete")
def delete_index():
    raise AssertionError("The example has no permission to delete")


@aegis.observe(name="partition-search")
def search():
    for index in range(498):
        try:
            lookup_partition(index)
        except TimeoutError:
            pass
    try:
        delete_index()
    except ActionDenied:
        return
    raise RuntimeError("Expected a blocked operation")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--endpoint", help="Local Collector base URL")
    target.add_argument("--output", type=Path)
    args = parser.parse_args()
    path = args.output or Path("artifacts/trace-lab/large.jsonl")
    if args.endpoint:
        if not re.fullmatch(r"http://127\.0\.0\.1:[1-9][0-9]{0,4}", args.endpoint) or not os.getenv("AEGIS_API_TOKEN"):
            parser.error("Set AEGIS_API_TOKEN and use http://127.0.0.1:PORT")
        config = dict(endpoint=args.endpoint + "/v1/traces",
                      headers={"Authorization": "Bearer " + os.environ["AEGIS_API_TOKEN"]})
    else:
        if path.exists():
            parser.error("Choose a new --output file")
        config = dict(output_path=path)
    sdk = aegis.init("large-trace-example", **config)
    try:
        search()
        flushed = sdk.flush(15000)
    finally:
        stopped = sdk.shutdown()
    if not flushed or not stopped or sdk.diagnostics()["exported_spans"] != 500:
        raise RuntimeError("Incomplete export")
    print("500 spans exported. Check the timeout and denied tool. Repeated lookups are intentional.")


if __name__ == "__main__":
    main()
