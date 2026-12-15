"""Summarize private request attempts without exposing RPC payloads."""
from collections import Counter, defaultdict
from pathlib import Path
import json
import sys


def report(path):
    sources=defaultdict(Counter)
    if path.exists():
        for line in path.read_text().splitlines():
            item=json.loads(line)
            bucket=sources[item['url']]
            bucket.update(http=1,requests=item['calls'],successful=item['ok'],
                          bytes=item['bytes'],seconds=item['seconds'],
                          rateLimited=int(item.get('status')==429),
                          timeout=int('timeout' in item.get('error','').lower()),
                          empty=item.get('empty',0),missingBlocks=item.get('missing',0))
    return {k:dict(v,successRate=v['successful']/v['requests']) for k,v in sources.items()}


if __name__=='__main__':
    print(json.dumps(report(Path(sys.argv[1])/'requests.jsonl'),indent=2))
