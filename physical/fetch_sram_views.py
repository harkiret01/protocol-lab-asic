"""Fetch unmodified, checksum-pinned IHP SRAM views for simulation/inspection."""
from __future__ import annotations
import argparse
import errno
import hashlib
import http.client
import json
from pathlib import Path
import socket
import time
import urllib.error
import urllib.request

ROOT=Path(__file__).resolve().parents[1]

BACKOFF = (1, 2, 4)
TRANSIENT_ERRNOS = {errno.ETIMEDOUT, errno.ECONNREFUSED, errno.ENETDOWN,
                    errno.ENETUNREACH, errno.EHOSTUNREACH, socket.EAI_AGAIN}


def is_transient(error):
    if isinstance(error, urllib.error.HTTPError):
        return 500 <= error.code < 600
    if isinstance(error, urllib.error.URLError):
        error = error.reason
    return isinstance(error, (TimeoutError, ConnectionError, http.client.IncompleteRead)) or (
        isinstance(error, OSError) and error.errno in TRANSIENT_ERRNOS
    )


def fetch_verified(name, item, *, opener=urllib.request.urlopen, sleep=time.sleep):
    for attempt in range(len(BACKOFF) + 1):
        try:
            with opener(item["url"], timeout=60) as response:
                data = response.read()
        except (OSError, http.client.HTTPException) as error:
            if attempt == len(BACKOFF) or not is_transient(error):
                raise SystemExit(f"Download failed for {name} after {attempt + 1} attempt(s): {error}") from error
            delay = BACKOFF[attempt]
            print(f"Retrying {name} in {delay}s after {error}", flush=True)
            sleep(delay)
        else:
            if hashlib.sha256(data).hexdigest() != item["sha256"]:
                raise SystemExit(f"Checksum mismatch: {name}")
            return data


def main()->None:
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,default=ROOT/"build/pdk/sram")
    parser.add_argument("--models-only",action="store_true")
    args=parser.parse_args()
    lock=json.loads((ROOT/"physical/sram_views.lock.json").read_text())
    args.output.mkdir(parents=True,exist_ok=True)
    for name,item in lock["files"].items():
        if args.models_only and not name.endswith(".v"):continue
        path=args.output/name
        if not path.exists() or hashlib.sha256(path.read_bytes()).hexdigest()!=item["sha256"]:
            path.write_bytes(fetch_verified(name, item))
        print(f"Verified {name}")

if __name__=="__main__":main()
