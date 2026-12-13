import argparse
import os
import sys

from .service import build_worker, enqueue, open_state


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m math_backtest")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("worker", help="claim and run backtest jobs")
    q = sub.add_parser("enqueue", help="queue a backtest job")
    q.add_argument("symbol")
    q.add_argument("strategy_id")
    q.add_argument("strategy_version")
    args = parser.parse_args(argv)
    root = os.environ.get("MATH_BACKTEST_ROOT", "backtest")
    dsn = os.environ.get("MATH_BACKTEST_POSTGRES_DSN")
    if args.command == "enqueue":
        state = open_state(root, dsn)
        try:
            print(enqueue(state, args.symbol, args.strategy_id, args.strategy_version).id)
        finally:
            state.close()
        return 0
    if os.environ.get("MATH_BACKTEST_STATE") == "postgres" and not dsn:
        print("MATH_BACKTEST_POSTGRES_DSN is required for postgres state", file=sys.stderr)
        return 2
    return build_worker(root, dsn, node_id=os.environ.get("MATH_BACKTEST_NODE_ID")).run()


if __name__ == "__main__":
    raise SystemExit(main())
