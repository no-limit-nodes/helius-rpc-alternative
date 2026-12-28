// A made-up app that uses many Helius features, for testing scan.py. The key is fake.
import { Connection, PublicKey } from "@solana/web3.js";
import { createHelius } from "helius-sdk";

const RPC = "https://mainnet.helius-rpc.com/?api-key=00000000-1111-2222-3333-444444444444";
const WS = `wss://mainnet.helius-rpc.com/?api-key=${process.env.HELIUS_API_KEY}`;
const SENDER = "https://beta.helius-rpc.com/fast";
const connection = new Connection(RPC, { wsEndpoint: WS });

await connection.getLatestBlockhash();
await connection.getTokenAccountsByOwner(owner, { mint });
await rpc("getAssetsByOwner", { ownerAddress: owner });
await rpc("getPriorityFeeEstimate", [{ accountKeys }]);
await rpc("getTransactionsForAddress", [address]);
await fetch(`https://api.helius.xyz/v0/webhooks?api-key=${process.env.HELIUS_API_KEY}`);
