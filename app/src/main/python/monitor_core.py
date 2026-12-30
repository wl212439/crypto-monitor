import os
import time
import json
import asyncio
import ssl
import urllib.request
import monitor_all

_STOP = False

try:
    import certifi
    SSL_CTX = ssl.create_default_context(cafile=certifi.where())
except Exception:
    SSL_CTX = None

if SSL_CTX is not None:
    _orig_urlopen = urllib.request.urlopen
    def _safe_urlopen(req, timeout=12):
        try:
            return _orig_urlopen(req, timeout=timeout, context=SSL_CTX)
        except TypeError:
            return _orig_urlopen(req, timeout=timeout)
    urllib.request.urlopen = _safe_urlopen

def request_stop():
    global _STOP
    _STOP = True

def start_loop(bridge, log_dir, proxy_str=""):
    global _STOP
    _STOP = False

    if proxy_str:
        os.environ["http_proxy"] = proxy_str
        os.environ["https_proxy"] = proxy_str
        os.environ["HTTP_PROXY"] = proxy_str
        os.environ["HTTPS_PROXY"] = proxy_str

    os.makedirs(log_dir, exist_ok=True)
    monitor_all.SIGNAL_LOG = os.path.join(log_dir, "signals.jsonl")

    orig_save = monitor_all.save
    def save_and_notify(obj):
        orig_save(obj)
        try:
            bridge.callAttr("onSignal", json.dumps(obj, ensure_ascii=False))
        except Exception:
            pass
    monitor_all.save = save_and_notify

    while not _STOP:
        try:
            asyncio.run(monitor_all.run_cycle())
        except Exception:
            pass
        interval = int(monitor_all.CONFIG.get("POLL_INTERVAL", 45))
        for _ in range(interval):
            if _STOP:
                break
            time.sleep(1)
