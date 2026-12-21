"""Produce two local traces with a real Runtime decision and a synthetic lookup retry."""

import argparse
from pathlib import Path
import time

import aegis
from aegis_policy import Policy, Rule
from aegis_runtime import ActionDenied, Runtime


@aegis.tool(permission="orders.read")
def lookup_order(*, timeout=False):
    time.sleep(0.12 if timeout else 0.03)
    if timeout:
        raise TimeoutError("Synthetic lookup timeout")
    return "demo-order"


@aegis.observe(name="refund-agent")
def agent(candidate, receipts):
    effect = "deny" if candidate else "allow"
    rule = Rule("refund-" + effect, effect, ("support",), ("refund_order",), ("orders.refund",))
    runtime = Runtime(Policy("v2" if candidate else "v1", (rule,)), subject="support")

    @runtime.tool(permission="orders.refund")
    def refund_order(order):
        receipts.append(order)

    try:
        order = lookup_order(timeout=candidate)
    except TimeoutError:
        order = lookup_order()
    try:
        refund_order(order)
    except ActionDenied:
        return "blocked"
    return "returned"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("artifacts/trace-lab/orders.jsonl"))
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Output already exists. Choose a fresh --output path.")
    sdk = aegis.init("synthetic-orders", output_path=args.output)
    receipts = []
    try:
        results = [agent(False, receipts), agent(True, receipts)]
        flushed = aegis.flush()
    finally:
        stopped = aegis.shutdown()
    if results != ["returned", "blocked"] or receipts != ["demo-order"]:
        raise RuntimeError("Unexpected tool calls or policy outcome")
    if not flushed or not stopped or sdk.diagnostics()["exported_spans"] != 7:
        raise RuntimeError("Incomplete export")
    print(f"Open {args.output} in Aegis Trace Lab. A returned, B retried lookup and blocked refund.")


if __name__ == "__main__":
    main()
