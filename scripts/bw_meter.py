"""Process-local network budget and private per-attempt telemetry."""
from contextvars import ContextVar
import json
import time
from email.utils import parsedate_to_datetime
from contextlib import contextmanager


_send = ContextVar('send', default=None)


def post(url, *, session=None, **kwargs):
    import requests
    send = (session or requests).post
    hook = _send.get()
    return hook(send,url,**kwargs) if hook else send(url,**kwargs)


@contextmanager
def meter(root, limit):
    started = time.monotonic()
    def measured(send,url,**kwargs):
        nonlocal limit
        payload=kwargs['json']
        size=len(payload) if isinstance(payload,list) else 1
        if limit<size:
            raise RuntimeError('request budget exhausted')
        limit-=size
        start=time.monotonic()
        entry=dict(url=url,calls=size,ok=0,bytes=0,started=time.time(),
                   method=payload[0]['method'] if isinstance(payload,list) else payload.get('method','stream'))
        try:
            response=send(url,**kwargs)
            entry.update(status=response.status_code,bytes=len(response.content))
            retry=response.headers.get('Retry-After')
            if retry:
                delay=int(retry) if retry.isdecimal() else parsedate_to_datetime(retry).timestamp()-time.time()
                entry['retryAfter']=retry
                # Retain the server's deadline even if killed during the wait.
                if root.name == 'daily':
                    tmp = root/'retry-until.tmp'
                    tmp.write_text(str(time.time()+max(0,delay)))
                    tmp.replace(root/'retry-until')
                time.sleep(max(0,delay))
            if response.ok:
                if isinstance(payload,dict) and payload.get('type')=='evm':
                    entry['ok']=int(bool(response.content.strip()))
                else:
                    rows=response.json()
                    if isinstance(rows,dict):
                        rows=[rows]
                    entry.update(ok=sum(r.get('result') is not None for r in rows),
                                 empty=sum(r.get('result')==[] for r in rows),
                                 missing=sum('header not found' in str(r.get('error')) for r in rows))
            return response
        except Exception as error:
            entry['error']=type(error).__name__
            raise
        finally:
            entry.update(seconds=time.monotonic()-start,elapsed=time.monotonic()-started)
            with (root/'requests.jsonl').open('a') as log:
                print(json.dumps(entry),file=log)
    token=_send.set(measured)
    try:
        yield
    finally:
        _send.reset(token)
