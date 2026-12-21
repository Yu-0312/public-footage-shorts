#!/usr/bin/env python3
"""Recheck an existing render. Exit 1 on any gate failure; never publishes it."""
import argparse
import json
from pathlib import Path
import sys
from quality import validate_spec, verify_video


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('spec');parser.add_argument('video')
    parser.add_argument('--report',help='optional JSON report path')
    args=parser.parse_args()
    try:
        spec=json.loads(Path(args.spec).read_text(encoding='utf-8'))
        if not isinstance(spec,dict): raise ValueError('spec must be an object')
        result=verify_video(args.video,spec,validate_spec(spec))
    except (OSError,ValueError,KeyError,TypeError) as e:
        result={'passed':False,'checks':[{'name':'preflight','passed':False,'detail':str(e)}]}
    text=json.dumps(result,ensure_ascii=False,indent=2)
    if args.report:
        out=Path(args.report);out.parent.mkdir(parents=True,exist_ok=True);out.write_text(text,encoding='utf-8')
    print(text)
    return 0 if result['passed'] else 1


if __name__=='__main__': sys.exit(main())
