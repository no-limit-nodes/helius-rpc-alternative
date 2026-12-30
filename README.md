<h1 align="center">Helius RPC Alternative: Migration Kit for Moving Solana RPC to NoLimitNodes</h1>

<p align="center">
  <b>Find every Helius-specific call in your code, then prove the new Solana RPC gives the same answers before you switch.</b><br>
  <sub>Two Python tools with no dependencies, plus a method-by-method map. Built by <a href="https://nolimitnodes.com">NoLimitNodes</a>. The comparison tool works with any Solana RPC.</sub>
</p>

<p align="center">
  <a href="./LICENSE"><img alt="MIT License" src="https://img.shields.io/badge/license-MIT-lightgrey?style=flat-square"></a>
  <a href="#quickstart"><img alt="Python 3.9+" src="https://img.shields.io/badge/python-3.9%2B-blue?style=flat-square"></a>
  <a href="#quickstart"><img alt="No dependencies" src="https://img.shields.io/badge/dependencies-none-green?style=flat-square"></a>
  <a href="https://nolimitnodes.com"><img alt="Powered by NoLimitNodes" src="https://img.shields.io/badge/powered%20by-NoLimitNodes-FBDE00?style=flat-square&labelColor=000000"></a>
</p>

<p align="center">
  <a href="#quickstart">Quickstart</a> ·
  <a href="#what-changes-and-what-does-not">Method map</a> ·
  <a href="#change-the-connection">Code changes</a> ·
  <a href="#switch-over-safely">Switch over</a> ·
  <a href="#limits">Limits</a> ·
  <a href="#faq">FAQ</a>
</p>

---

> [!NOTE]
> Independent project by NoLimitNodes, not affiliated with Helius. Both tools are read-only. `scan.py` runs offline, and `compare.py` never sends a transaction.

## What this is

Standard Solana JSON-RPC works the same at every provider, so most calls move with a new URL and key. The work is in the provider-specific parts. This kit finds them (`scan.py`) and checks the rest against your new endpoint (`compare.py`).

## Quickstart

```bash
git clone https://github.com/no-limit-nodes/helius-rpc-alternative
cd helius-rpc-alternative

# 1. What in my project depends on Helius?
python3 scan.py ~/code/my-solana-app

# 2. Does the new endpoint give the same answers?
export OLD_RPC_URL="<the RPC URL you use today>"
export NLN_API_KEY="<your NoLimitNodes key>"
python3 compare.py
```

`scan.py` sorts each match into one of three groups. API keys are hidden in its output:

```
Scanned 2 files, 12 Helius references

SWAP: change the URL and key (6)
  rpc-url: RPC URL: point it at the new endpoint and send the key as a header
    app.ts:5  const RPC = "https://mainnet.helius-rpc.com/?api-key=***";

REWRITE: replace with standard Solana calls or a stream (5)
  priority-fee: Use getRecentPrioritizationFees for your writable accounts and pick a percentile
    app.ts:13  await rpc("getPriorityFeeEstimate", [{ accountKeys }]);

SEPARATE: no standard RPC equivalent: plan it separately (1)
  das: DAS API: for plain SPL balances use getTokenAccountsByOwner; NFT and compressed-asset queries need a DAS index
    app.ts:12  await rpc("getAssetsByOwner", { ownerAddress: owner });

Standard methods this project calls (test them with compare.py):
  getLatestBlockhash,getTokenAccountsByOwner
```

`compare.py` asks both endpoints the same questions at the same moment. This sample compares two public endpoints, shortened:

```
check                        status  old ms  new ms  detail
cluster                      PASS         -       -  same cluster
getSlot                      PASS        47     125  new is 1 slots ahead (median of 5)
getTransaction               PASS        55     143  same answer
getProgramAccounts           FAIL        51       -  new: HTTP 403
```

| Status | Meaning |
|---|---|
| `PASS` | The new endpoint answers, and fixed data such as a finalized transaction is identical |
| `DIFF` | Both answer but differ. Live accounts can change between calls, so run it again |
| `FAIL` | The new endpoint refused, is on another cluster or is more than 25 slots behind |
| `SKIP` | Both endpoints refused |

The exit code is 1 if anything failed, so it can run in CI. Useful options: `--new URL` for another endpoint, `--methods getSlot,getTransaction` to test only what you use, and `--json`.

## What changes and what does not

| You use | On NoLimitNodes |
|---|---|
| Standard JSON-RPC methods | Same methods and parameters. Change the URL and send the key as a header |
| Standard WebSocket subscriptions | Same subscriptions on `wss://ws.mainnet.solana.nolimitnodes.com` |
| LaserStream gRPC with a Yellowstone client | Same subscribe request on `grpc.mainnet.solana.nolimitnodes.com:443`. Replay goes back up to 72 hours |
| `transactionSubscribe` | A [Yellowstone gRPC transactions filter](https://nolimitnodes.com/academy/yellowstone-grpc-filters-explained) |
| Webhooks | [Stream the same events instead](https://nolimitnodes.com/academy/helius-webhooks-alternative) |
| `getPriorityFeeEstimate` | `getRecentPrioritizationFees`, then pick a percentile |
| `getTransactionsForAddress` | `getSignaturesForAddress`, then `getTransaction` |
| `getProgramAccountsV2`, `getTokenAccountsByOwnerV2` | The standard methods, kept small with filters and `dataSlice` |
| Enhanced Transactions | `getTransaction` with `jsonParsed`, or [Enhanced Streams](https://nolimitnodes.com/docs/api-reference/enhanced-streams/overview) for decoded live events |
| Sender | `sendTransaction`, or [UltraSend](https://nolimitnodes.com/products/ultrasend) |
| DAS API (`getAsset`, `searchAssets`, ...) | Not part of standard RPC, and not offered by NoLimitNodes. For SPL balances use `getTokenAccountsByOwner`. Plan NFT and compressed-asset queries separately |

The Helius method names come from its public documentation, checked 28 December 2026.

## Change the connection

The key moves from the URL to an `x-api-key` header, which also keeps it out of logs that record URLs.

```bash
curl https://rpc.mainnet.solana.nolimitnodes.com \
  -H "Content-Type: application/json" \
  -H "x-api-key: $NLN_API_KEY" \
  -d '{"jsonrpc":"2.0","id":1,"method":"getSlot"}'
```

With `@solana/web3.js` ([full example](./examples/connection.ts)):

```ts
const connection = new Connection("https://rpc.mainnet.solana.nolimitnodes.com", {
  commitment: "confirmed",
  httpHeaders: { "x-api-key": process.env.NLN_API_KEY! },
});
```

> [!IMPORTANT]
> `httpHeaders` covers HTTP calls only. The web3.js `Connection` cannot add a header to its WebSocket, which `confirmTransaction` and `onAccountChange` use. Confirm by polling `getSignatureStatuses`, and open subscriptions with a client that can set headers, such as `ws`. Browsers cannot set WebSocket headers either, so go through your own backend and never ship the key to the browser.

## Switch over safely

1. Run `scan.py` and deal with the REWRITE and SEPARATE groups first.
2. Put the RPC URL and key in configuration, so that switching back is a config change.
3. Run `compare.py` from the server that will make the calls. Latency from your laptop says little about production.
4. Move reads first, then subscriptions, then `sendTransaction`.
5. Watch errors, 429s and slot lag for a few days before you turn the old key off.

[How to switch your Solana RPC endpoint without downtime](https://nolimitnodes.com/blog/solana-rpc-endpoint) covers each step in more detail.

## Plans and limits

NoLimitNodes charges a flat monthly price with per-second limits instead of credits. Pro is $49 a month and includes 200 RPC requests a second and 2 mainnet gRPC streams. Some methods have their own lower limit; for example, Pro allows 10 `getProgramAccounts` and 50 `sendTransaction` calls a second.

See [pricing](https://nolimitnodes.com/pricing), [rate limits](https://nolimitnodes.com/rate-limits) and the full [NoLimitNodes vs Helius comparison](https://nolimitnodes.com/compare/nolimitnodes-vs-helius).

## Limits

- `scan.py` matches text. It can miss names built at runtime, and it can flag a comment or your own function with the same name.
- `compare.py` tests one example of each method, not your exact parameters, load or WebSocket subscriptions.
- Its latency figures are a handful of samples from one machine, not a benchmark.

## Run the tests

```bash
python3 -m unittest discover -s tests   # 9 tests, offline
```

## FAQ

<details>
<summary><b>What is a Helius RPC alternative?</b></summary>

Any Solana RPC that serves the standard JSON-RPC methods your app calls. NoLimitNodes does, on a flat monthly price. Run `compare.py` to check it against your current endpoint.
</details>

<details>
<summary><b>Can I just change the RPC URL?</b></summary>

If your project uses only standard methods, yes: change the URL and send the key as a header. Run `scan.py` to find out.
</details>

<details>
<summary><b>Can I keep Helius for some calls?</b></summary>

Yes. Endpoints are independent, so you can move RPC and streams and keep DAS calls where they are.
</details>

<details>
<summary><b>Does the scanner upload my code or keys?</b></summary>

No. It makes no network requests, and it hides keys in its output. If it reports a key written in your source, move the key to the environment and rotate it.
</details>

<details>
<summary><b>Will my LaserStream client work?</b></summary>

If it is a standard Yellowstone gRPC client, change the endpoint and key. If it uses the `helius-laserstream` package, switch to a standard client first. The [TypeScript client lesson](https://nolimitnodes.com/academy/first-yellowstone-grpc-client-typescript) has working code.
</details>

## Learn more

- [NoLimitNodes Solana RPC](https://nolimitnodes.com/products/rpc-nodes)
- [RPC provider evaluation workbook](https://nolimitnodes.com/academy/solana-rpc-provider-evaluation-workbook)
- [solana-rpc-snippets](https://github.com/no-limit-nodes/solana-rpc-snippets): copy-paste RPC calls
- [yellowstone-grpc-typescript-client](https://github.com/no-limit-nodes/yellowstone-grpc-typescript-client): streaming with reconnects

## Contributing

Issues and pull requests are welcome, especially patterns `scan.py` misses. Add a test for each one.

## License

[MIT](./LICENSE)

## Related repositories

More open-source tools from NoLimitNodes:

- [solana-rpc-endpoints](https://github.com/no-limit-nodes/solana-rpc-endpoints): Free Solana RPC endpoints, tested for latency, slot lag and method support
- [solana-rpc-snippets](https://github.com/no-limit-nodes/solana-rpc-snippets): Copy-paste Solana RPC API snippets in curl, TypeScript, JavaScript and Python
- [solana-rpc-benchmark](https://github.com/no-limit-nodes/solana-rpc-benchmark): Benchmark latency, error rate and slot lag across Solana RPC endpoints
- [send-solana-transactions-that-land](https://github.com/no-limit-nodes/send-solana-transactions-that-land): Send Solana transactions with the right blockhash, compute limit and priority fee
- [solana-priority-fee-api](https://github.com/no-limit-nodes/solana-priority-fee-api): Live Solana priority fee and tip estimates
- [solana-token-holders](https://github.com/no-limit-nodes/solana-token-holders): Get every holder of an SPL or Token-2022 token with one RPC call
- [rpcx-examples](https://github.com/no-limit-nodes/rpcx-examples): Custom read-only Solana RPC methods for many wallets in one call

See [all NoLimitNodes repositories](https://github.com/no-limit-nodes).

---

<p align="center">
  <b>Flat-price Solana RPC, WebSocket and gRPC.</b><br>
  <a href="https://nolimitnodes.com/products/rpc-nodes">Get a NoLimitNodes endpoint →</a>
</p>
