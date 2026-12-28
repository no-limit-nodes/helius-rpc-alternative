// @solana/web3.js on NoLimitNodes. Run: NLN_API_KEY=... node examples/connection.ts   (Node 22.18 or newer)
import { Connection } from "@solana/web3.js";

const key = process.env.NLN_API_KEY;
if (!key) throw new Error("set NLN_API_KEY");

// Before: new Connection("https://mainnet.helius-rpc.com/?api-key=...")
export const connection = new Connection(
  process.env.RPC_URL ?? "https://rpc.mainnet.solana.nolimitnodes.com",
  { commitment: "confirmed", httpHeaders: { "x-api-key": key } },
);

console.log("slot", await connection.getSlot());
