"""Offline tests: python3 -m unittest discover -s tests"""
import contextlib
import io
import json
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import compare
import scan


def rules(line: str) -> set:
    return {f["rule"] for f in scan.scan_text(line, "x")[0]}


class Scan(unittest.TestCase):
    def test_sample_app(self):
        r = scan.scan(ROOT / "tests" / "sample-app")
        self.assertEqual({f["rule"] for f in r["findings"]},
                         {"sdk", "rpc-url", "hardcoded-key", "websocket", "env", "sender", "das", "priority-fee",
                          "tx-history", "rest-webhooks", "laserstream"})
        self.assertEqual(r["standard_methods"], ["getLatestBlockhash", "getTokenAccountsByOwner"])

    def test_keys_are_never_printed(self):
        r = scan.scan(ROOT / "tests" / "sample-app")
        self.assertNotIn("00000000-1111", scan.report(r) + json.dumps(r))

    def test_each_host_gets_one_kind_of_rule(self):
        self.assertEqual(rules("https://mainnet.helius-rpc.com"), {"rpc-url"})
        self.assertEqual(rules("https://abc-456-fast-mainnet.helius-rpc.com"), {"rpc-url"})
        self.assertEqual(rules("wss://devnet.helius-rpc.com"), {"websocket"})
        self.assertEqual(rules("https://laserstream-mainnet-ewr.helius-rpc.com"), {"laserstream"})
        self.assertEqual(rules("https://beta.helius-rpc.com/fast?swqos_only=true"), {"sender"})

    def test_standard_code_is_left_alone(self):
        for line in ("connection.getTokenAccountsByOwner(o)", "getProgramAccounts(p)", "https://api.mainnet.solana.com",
                     "getRecentPrioritizationFees", "const asset = getAssets()"):
            self.assertEqual(rules(line), set(), line)
        self.assertEqual(rules("getProgramAccountsV2"), {"v2-methods"})


class Node(BaseHTTPRequestHandler):
    """A small fake RPC node. The server's `opts` change how it behaves."""
    protocol_version = "HTTP/1.1"

    def do_POST(self):
        req, o = json.loads(self.rfile.read(int(self.headers["Content-Length"]))), self.server.opts
        m, status = req["method"], 200
        self.server.seen.append((m, self.headers.get("x-api-key")))
        value = {"getGenesisHash": o.get("genesis", "G"), "getSlot": o.get("slot", 1000), "getBlocks": [800, 801],
                 "getBlock": {"signatures": ["S"], "blockhash": o.get("hash", "H"), "parentSlot": 1, "blockHeight": 2},
                 "getBlockTime": 5}.get(m)
        out = {"jsonrpc": "2.0", "id": 1, "result": value}
        if m in o.get("refuse", ()):
            status, out = 403, {"error": "no"}
        elif value is None:
            out = {"jsonrpc": "2.0", "id": 1, "error": {"code": -32601, "message": "Method not found"}}
        data = json.dumps(out).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


class Compare(unittest.TestCase):
    def node(self, **opts):
        srv = ThreadingHTTPServer(("127.0.0.1", 0), Node)
        srv.daemon_threads = True
        srv.opts, srv.seen = opts, []
        threading.Thread(target=srv.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return srv, f"http://127.0.0.1:{srv.server_port}"

    def run_pair(self, new_opts, **kw):
        (_, a), (_, b) = self.node(), self.node(**new_opts)
        old, new = compare.Endpoint("old", a), compare.Endpoint("new", b)
        self.addCleanup(old.close)
        self.addCleanup(new.close)
        rows = compare.run(old, new, samples=2, **kw)
        return {r["check"]: r["status"] for r in rows}

    def test_same_node(self):
        got = self.run_pair({})
        self.assertEqual((got["cluster"], got["getSlot"], got["getBlock"], got["getBalance"]),
                         ("PASS", "PASS", "PASS", "SKIP"))

    def test_problems_are_reported(self):
        self.assertEqual(self.run_pair({"genesis": "X"}), {"cluster": "FAIL"})
        self.assertEqual(self.run_pair({"hash": "X"})["getBlock"], "DIFF")
        self.assertEqual(self.run_pair({"slot": 900})["getSlot"], "FAIL")
        self.assertEqual(self.run_pair({"refuse": ["getBlockTime"]})["getBlockTime"], "FAIL")

    def test_methods_filter(self):
        self.assertEqual(set(self.run_pair({}, methods=["getBlock"])), {"cluster", "getSlot", "getBlock"})

    def test_key_goes_only_to_the_default_endpoint(self):
        (old, a), (new, b) = self.node(), self.node()
        for default in (b, compare.NLN_RPC):
            with mock.patch.dict("os.environ", {"NLN_API_KEY": "secret"}, clear=True), \
                    mock.patch.object(compare, "NLN_RPC", default), contextlib.redirect_stdout(io.StringIO()) as out, \
                    mock.patch.object(sys, "argv", ["compare.py", "--old", a + "/?api-key=hidden", "--new", b, "--samples", "1"]):
                new.seen.clear()
                self.assertEqual(compare.main(), 0)
            self.assertEqual({k for _, k in new.seen}, {"secret"} if default == b else {None})
            self.assertEqual({k for _, k in old.seen}, {None})
            self.assertNotIn("hidden", out.getvalue())

    def test_never_sends_a_transaction(self):
        self.assertNotIn("sendTransaction", compare.checks({"slot": 1, "signature": "S"}))


if __name__ == "__main__":
    unittest.main()
