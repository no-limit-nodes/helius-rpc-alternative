#!/usr/bin/env python3
"""Send the same read-only calls to two Solana RPC endpoints and compare the answers.

  export OLD_RPC_URL="https://..."     # the endpoint you use today
  export NLN_API_KEY="..."             # the new endpoint is NoLimitNodes by default
  python3 compare.py

  python3 compare.py --new https://another-endpoint --methods getSlot,getTransaction

Never sends a transaction. Standard library only (Python 3.9+). Exit code 1 if a check fails.
"""
from __future__ import annotations

import argparse
import http.client
import json
import os
import statistics
import sys
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

NLN_RPC = "https://rpc.mainnet.solana.nolimitnodes.com"
USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
TOKEN = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
TOKEN_2022 = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"
SMALL_MINT = "7xeCGuvvBwYNU3ybpzLvmMM89qzzfdt2EgDKE79Wpump"  # a Token-2022 mint with few holders
WALLET = "vines1vzrYbzLMRdu58ou5XTby4qAqVRLmqo36NKPTg"
MAX_SLOT_LAG = 25  # about 5 seconds of 200 ms slots


class RpcError(Exception):
    pass


class Endpoint:
    def __init__(self, name: str, url: str, headers: dict | None = None):
        self.name, self.u = name, urllib.parse.urlsplit(url)
        if self.u.scheme not in ("http", "https") or not self.u.hostname:
            raise ValueError(f"{name}: not an http(s) URL")
        self.path = (self.u.path or "/") + (f"?{self.u.query}" if self.u.query else "")
        self.headers = {"Content-Type": "application/json", "User-Agent": "helius-rpc-alternative/1.0", **(headers or {})}
        self.conn = None

    @property
    def host(self) -> str:  # the only part of the URL that is ever printed
        return self.u.hostname

    def close(self) -> None:
        if self.conn:
            self.conn.close()
            self.conn = None

    def call(self, method: str, params: list | None = None) -> tuple:
        """(result, milliseconds) over one kept-alive connection."""
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or []})
        for attempt in range(4):
            try:
                if self.conn is None:
                    cls = http.client.HTTPSConnection if self.u.scheme == "https" else http.client.HTTPConnection
                    self.conn = cls(self.u.hostname, self.u.port, timeout=20)
                    self.conn.connect()
                t0 = time.perf_counter()
                self.conn.request("POST", self.path, body, self.headers)
                resp = self.conn.getresponse()
                raw = resp.read()
                ms = (time.perf_counter() - t0) * 1000
            except (OSError, http.client.HTTPException) as e:
                self.close()
                if attempt == 3:
                    raise RpcError(type(e).__name__) from None
                time.sleep(0.3 * 2**attempt)
                continue
            if resp.status == 429 and attempt < 3:
                time.sleep(1.0 * 2**attempt)
                continue
            if resp.status >= 400:
                raise RpcError(f"HTTP {resp.status}")
            try:
                out = json.loads(raw)
            except ValueError:
                raise RpcError("the reply is not JSON") from None
            if "error" in out:
                raise RpcError(str(out["error"].get("message", out["error"]))[:120])
            return out["result"], ms
        raise RpcError("rate limited")


def both(old: Endpoint, new: Endpoint, method: str, params: list | None = None) -> list:
    """Ask both at the same moment. Each entry is (result, ms) or an RpcError."""
    def one(ep):
        try:
            return ep.call(method, params)
        except RpcError as e:
            return e
    with ThreadPoolExecutor(2) as pool:
        return list(pool.map(one, (old, new)))


def anchor(old: Endpoint) -> dict:
    """A finalized block and one of its transactions, which every node must describe identically."""
    tip = old.call("getSlot", [{"commitment": "finalized"}])[0] - 200
    slot = old.call("getBlocks", [tip, tip + 20, {"commitment": "finalized"}])[0][0]
    block = old.call("getBlock", [slot, {"transactionDetails": "signatures", "rewards": False,
                                         "maxSupportedTransactionVersion": 1}])[0]
    return {"slot": slot, "signature": block["signatures"][0]}


def checks(a: dict) -> dict:
    """method -> (params, the part of the answer that must be equal, or None to test only that it answers)"""
    fin = {"commitment": "finalized"}
    return {
        "getBlock": ([a["slot"], {"transactionDetails": "none", "rewards": False, "maxSupportedTransactionVersion": 1}],
                     lambda r: (r["blockhash"], r["parentSlot"], r["blockHeight"])),
        "getBlockTime": ([a["slot"]], lambda r: r),
        "getBlocks": ([a["slot"], a["slot"] + 5, fin], lambda r: r),
        "getTransaction": ([a["signature"], {"encoding": "json", "maxSupportedTransactionVersion": 1}],
                           lambda r: (r["slot"], r["meta"]["fee"], r["meta"]["err"], r["meta"]["postBalances"],
                                      r["transaction"])),
        "getSignatureStatuses": ([[a["signature"]], {"searchTransactionHistory": True}],
                                 lambda r: (r["value"][0]["slot"], r["value"][0]["err"])),
        "getAccountInfo": ([USDC, {"encoding": "jsonParsed", **fin}],
                           lambda r: (r["value"]["owner"], r["value"]["data"]["parsed"]["info"]["decimals"],
                                      r["value"]["data"]["parsed"]["info"]["mintAuthority"])),
        "getMultipleAccounts": ([[TOKEN, TOKEN_2022], {"encoding": "base64", **fin}],
                                lambda r: [(v["owner"], v["executable"], v["data"][0]) for v in r["value"]]),
        "getTokenAccountsByOwner": ([WALLET, {"programId": TOKEN}, {"encoding": "jsonParsed", **fin}],
                                    lambda r: sorted(v["pubkey"] for v in r["value"])),
        "getProgramAccounts": ([TOKEN_2022, {"encoding": "base64", "dataSlice": {"offset": 0, "length": 0}, **fin,
                                             "filters": [{"memcmp": {"offset": 0, "bytes": SMALL_MINT}}]}],
                               lambda r: sorted(v["pubkey"] for v in r)),
        "getBalance": ([WALLET, fin], None),
        "getTokenSupply": ([USDC], None),
        "getTokenLargestAccounts": ([USDC], None),
        "getSignaturesForAddress": ([WALLET, {"limit": 5}], None),
        "getLatestBlockhash": ([], None),
        "getBlockHeight": ([], None),
        "getEpochInfo": ([], lambda r: (r["epoch"], r["slotsInEpoch"])),
        "getRecentPrioritizationFees": ([[USDC]], None),
    }


def run(old: Endpoint, new: Endpoint, methods: list | None = None, samples: int = 10) -> list:
    rows = []

    def add(name, status, detail, ms=(None, None)):
        rows.append({"check": name, "status": status, "detail": detail, "old_ms": ms[0], "new_ms": ms[1]})

    a, b = both(old, new, "getGenesisHash")
    for ep, r in ((old, a), (new, b)):
        if isinstance(r, RpcError):
            add("cluster", "FAIL", f"{ep.name} endpoint: {r}")
            return rows
    add("cluster", "PASS" if a[0] == b[0] else "FAIL",
        "same cluster" if a[0] == b[0] else "the endpoints are on different clusters")
    if a[0] != b[0]:
        return rows

    lags, times = [], ([], [])
    for _ in range(samples):
        a, b = both(old, new, "getSlot", [{"commitment": "processed"}])
        if isinstance(a, RpcError) or isinstance(b, RpcError):
            continue
        lags.append(a[0] - b[0])
        times[0].append(a[1])
        times[1].append(b[1])
    if lags:
        lag = statistics.median(lags)
        word = "level" if lag == 0 else f"new is {abs(lag):g} slots {'behind' if lag > 0 else 'ahead'}"
        add("getSlot", "PASS" if lag <= MAX_SLOT_LAG else "FAIL", f"{word} (median of {len(lags)})",
            tuple(statistics.median(t) for t in times))
    else:
        add("getSlot", "FAIL", "no sample succeeded on both")

    for method, (params, pick) in checks(anchor(old)).items():
        if methods and method not in methods:
            continue
        a, b = both(old, new, method, params)
        ms = tuple(None if isinstance(r, RpcError) else r[1] for r in (a, b))
        if isinstance(b, RpcError):
            both_fail = isinstance(a, RpcError)
            add(method, "SKIP" if both_fail else "FAIL", f"{'both refuse' if both_fail else 'new'}: {b}", ms)
        elif isinstance(a, RpcError):
            add(method, "PASS", f"new answers; old: {a}", ms)
        elif pick is None:
            add(method, "PASS", "both answer", ms)
        else:
            try:
                same = pick(a[0]) == pick(b[0])
            except (KeyError, TypeError, IndexError):
                same = False
            add(method, "PASS" if same else "DIFF", "same answer" if same else "the answers differ, run it again", ms)
    return rows


def table(rows: list) -> str:
    f = lambda v: "-" if v is None else f"{v:.0f}"
    out = [f"{'check':<28} {'status':<6} {'old ms':>7} {'new ms':>7}  detail"]
    out += [f"{r['check']:<28} {r['status']:<6} {f(r['old_ms']):>7} {f(r['new_ms']):>7}  {r['detail']}" for r in rows]
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser(description="Compare two Solana RPC endpoints before you switch")
    ap.add_argument("--old", default=os.environ.get("OLD_RPC_URL"), help="current endpoint (or set OLD_RPC_URL)")
    ap.add_argument("--new", default=os.environ.get("NEW_RPC_URL", NLN_RPC), help="new endpoint (default NoLimitNodes)")
    ap.add_argument("--methods", help="comma-separated list, for example the one scan.py prints")
    ap.add_argument("--samples", type=int, default=10, help="getSlot samples (default 10)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    if not args.old:
        ap.error("set OLD_RPC_URL or pass --old")
    headers, key = {}, os.environ.get("NLN_API_KEY", "").strip()
    if args.new == NLN_RPC:  # never send the key to another host
        if not key:
            ap.error("set NLN_API_KEY, or pass --new for another endpoint")
        headers["x-api-key"] = key
    try:
        old, new = Endpoint("old", args.old), Endpoint("new", args.new, headers)
        rows = run(old, new, [m.strip() for m in args.methods.split(",")] if args.methods else None, args.samples)
        old.close()
        new.close()
    except (ValueError, RpcError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(json.dumps(rows, indent=2) if args.json else f"old: {old.host}\nnew: {new.host}\n\n{table(rows)}")
    return 1 if any(r["status"] == "FAIL" for r in rows) else 0


if __name__ == "__main__":
    sys.exit(main())
