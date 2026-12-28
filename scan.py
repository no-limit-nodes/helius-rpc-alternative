#!/usr/bin/env python3
"""Find every place a codebase depends on Helius, and say what each one needs.

  python3 scan.py path/to/project
  python3 scan.py path/to/project --json

Runs locally and sends nothing anywhere. Standard library only (Python 3.9+).
API keys found in URLs are reported but never printed.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

SWAP, REWRITE, SEPARATE = "swap", "rewrite", "separate"
MEANING = {SWAP: "change the URL and key", REWRITE: "replace with standard Solana calls or a stream",
           SEPARATE: "no standard RPC equivalent: plan it separately"}

DAS = ("getAsset|getAssetBatch|getAssetProof|getAssetProofBatch|getAssetsByOwner|getAssetsByGroup|getAssetsByCreator"
       "|getAssetsByAuthority|getNftEditions|getSignaturesForAsset|getTokenAccounts|searchAssets")

# (id, kind, pattern, what to do). Checked in order; every match on a line is reported.
RULES = [
    ("sender", REWRITE, r"helius-rpc\.com/fast\b",
     "Helius Sender: send with standard sendTransaction, and drop the Sender tip instruction if nothing else needs it"),
    ("laserstream", SWAP, r"laserstream-[a-z0-9-]+\.helius-rpc\.com|helius-laserstream",
     "LaserStream: use a standard Yellowstone gRPC client with the new endpoint and x-api-key metadata"),
    ("websocket", SWAP, r"wss://[a-z0-9.-]*helius(?:-rpc\.com|\.xyz)",
     "WebSocket URL: standard subscriptions work as they are"),
    ("rpc-url", SWAP, r"(?<!wss://)(?<![a-z0-9.-])(?:https?://)?(?!laserstream-|api\.|api-)[a-z0-9.-]*helius(?:-rpc\.com|\.xyz)(?!/fast\b)",
     "RPC URL: point it at the new endpoint and send the key as a header"),
    ("rest-webhooks", REWRITE, r"/v0/webhooks\b|\b(?:create|edit|delete|get)Webhook(?:s|ByID)?\b",
     "Webhooks: subscribe to the same accounts or programs over gRPC or WebSocket"),
    ("rest-enhanced", REWRITE, r"/v0/(?:transactions|addresses)\b|\bparseTransactions?\b",
     "Enhanced Transactions: use getTransaction with jsonParsed and read the balance changes"),
    ("priority-fee", REWRITE, r"\bgetPriorityFeeEstimate\b",
     "Use getRecentPrioritizationFees for your writable accounts and pick a percentile"),
    ("tx-history", REWRITE, r"\bgetTransactionsForAddress\b",
     "Use getSignaturesForAddress, then getTransaction for each signature"),
    ("v2-methods", REWRITE, r"\b(?:getProgramAccountsV2|getTokenAccountsByOwnerV2)\b",
     "Use the standard method; keep responses small with filters and dataSlice"),
    ("tx-subscribe", REWRITE, r"\btransactionSubscribe\b",
     "Use a Yellowstone gRPC transactions filter, or logsSubscribe with one mentioned address"),
    ("das", SEPARATE, rf"\b(?:{DAS})\b",
     "DAS API: for plain SPL balances use getTokenAccountsByOwner; NFT and compressed-asset queries need a DAS index"),
    ("archive-state", SEPARATE, r"\b(?:getHistoricalAccountInfo|getHistoricalTokenAccountsByOwner|getTransfersByAddress)\b",
     "Helius-specific history method: check whether you can rebuild it from getTransaction"),
    ("sdk", REWRITE, r"""["']helius-sdk["']|\bfrom\s+helius\b|\bhelius(?:-sdk)?\s*=\s*["'{]""",
     "Helius SDK: replace with @solana/web3.js, @solana/kit or your language's standard client"),
    ("env", SWAP, r"\b[A-Z0-9_]*HELIUS[A-Z0-9_]*\b", "Environment variable: rename it and store the new value"),
]
COMPILED = [(i, k, re.compile(p), t) for i, k, p, t in RULES]
KEY = re.compile(r"(api-key=)([A-Za-z0-9-]{16,})", re.I)
UUID = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I)
SKIP_DIRS = {".git", "node_modules", "dist", "build", "target", "vendor", ".next", ".venv", "venv", "__pycache__"}
SKIP_FILES = {"package-lock.json", "yarn.lock", "pnpm-lock.yaml", "Cargo.lock", "poetry.lock", "uv.lock", "go.sum"}
MAX_BYTES = 1_000_000

# Standard JSON-RPC methods, so compare.py can test exactly what a project calls.
STANDARD = re.compile(r"\b(getAccountInfo|getBalance|getBlock|getBlockHeight|getBlockTime|getBlocks|getEpochInfo"
                      r"|getLatestBlockhash|getMultipleAccounts(?:Info)?|getProgramAccounts|getRecentPrioritizationFees"
                      r"|getSignatureStatuses|getSignaturesForAddress|getSlot|getTokenAccountBalance"
                      r"|getTokenAccountsByOwner|getTokenLargestAccounts|getTokenSupply|getTransaction"
                      r"|sendTransaction|simulateTransaction)\b")


def redact(line: str) -> str:
    return UUID.sub("***", KEY.sub(r"\1***", line))


def scan_text(text: str, name: str) -> tuple:
    findings, standard = [], set()
    for n, line in enumerate(text.splitlines(), 1):
        standard.update(m.replace("AccountsInfo", "Accounts") for m in STANDARD.findall(line))
        for rule, kind, pattern, todo in COMPILED:
            if pattern.search(line):
                findings.append({"file": name, "line": n, "rule": rule, "kind": kind, "todo": todo,
                                 "code": redact(line.strip())[:160]})
        if "helius" in line.lower() and (UUID.search(line) or re.search(r"api-key=[A-Za-z0-9-]{30,}", line)):
            findings.append({"file": name, "line": n, "rule": "hardcoded-key", "kind": SWAP,
                             "todo": "An API key is written in the source: move it to the environment and rotate it",
                             "code": redact(line.strip())[:160]})
    return findings, standard


def files(root: Path):
    if root.is_file():
        yield root
        return
    for folder, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for name in sorted(names):
            p = Path(folder) / name
            if name not in SKIP_FILES and not p.is_symlink() and p.stat().st_size <= MAX_BYTES:
                yield p


def scan(root: Path) -> dict:
    findings, standard, count = [], set(), 0
    for p in files(root):
        raw = p.read_bytes()
        if b"\0" in raw[:4096]:
            continue
        count += 1
        f, s = scan_text(raw.decode("utf-8", "replace"), str(p.relative_to(root)) if root.is_dir() else p.name)
        findings += f
        standard |= s
    return {"files_scanned": count, "findings": findings, "standard_methods": sorted(standard)}


def report(result: dict) -> str:
    out = [f"Scanned {result['files_scanned']} files, {len(result['findings'])} Helius references"]
    for kind in (SWAP, REWRITE, SEPARATE):
        rows = [f for f in result["findings"] if f["kind"] == kind]
        if not rows:
            continue
        out.append(f"\n{kind.upper()}: {MEANING[kind]} ({len(rows)})")
        for rule in dict.fromkeys(f["rule"] for f in rows):
            group = [f for f in rows if f["rule"] == rule]
            out.append(f"\n  {rule}: {group[0]['todo']}")
            out += [f"    {f['file']}:{f['line']}  {f['code']}" for f in group]
    if result["standard_methods"]:
        out.append("\nStandard methods this project calls (test them with compare.py):\n  "
                   + ",".join(result["standard_methods"]))
    return "\n".join(out)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Find Helius-specific code before you change RPC provider")
    ap.add_argument("path", type=Path)
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    args = ap.parse_args()
    if not args.path.exists():
        sys.exit(f"{args.path} does not exist")
    res = scan(args.path)
    print(json.dumps(res, indent=2) if args.json else report(res))
