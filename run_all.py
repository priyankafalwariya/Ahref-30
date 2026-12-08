"""Run everything: python run_all.py   (or --only audit / rank / keywords)"""
import argparse
import sys
import traceback

import keyword_research
import rank_tracker
import report
import site_audit
from common import load_config


def main():
    ap = argparse.ArgumentParser(description="SEO toolkit: rankings, keyword research, site audit")
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--only", nargs="*", choices=["rank", "keywords", "audit"])
    args = ap.parse_args()
    cfg = load_config(args.config)
    selected = args.only or ["rank", "keywords", "audit"]
    results = {"errors": {}}

    service = None
    if {"rank", "keywords"} & set(selected):
        try:
            from gsc_client import get_service
            service = get_service(cfg)
        except Exception as e:
            results["errors"]["Search Console connection"] = f"{type(e).__name__}: {e}"

    for name in selected:
        print(f"Running {name}...", flush=True)
        try:
            if name == "audit":
                results[name] = site_audit.run(cfg)
            elif service is None:
                raise RuntimeError("skipped because Search Console isn't connected")
            elif name == "rank":
                results[name] = rank_tracker.run(cfg, service=service)
            else:
                results[name] = keyword_research.run(cfg, service=service)
        except Exception as e:
            traceback.print_exc()
            results["errors"][name] = f"{type(e).__name__}: {e}"

    path = report.write_report(results, cfg)
    report.notify_slack(results, cfg, path)
    print(f"\nReport written to {path}")
    ran = [s for s in selected if s in results]
    return 0 if ran else 1


if __name__ == "__main__":
    sys.exit(main())
