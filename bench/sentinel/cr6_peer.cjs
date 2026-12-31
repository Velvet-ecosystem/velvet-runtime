// Standalone test peer. Only disposable fixture keys and fixed local context.
const crypto = require("node:crypto");
const readline = require("node:readline");

function challenge(frame, raw) {
  const nonce = frame.subarray(5, 69).toString("latin1");
  if (!/^[0-9a-f]{64}$/.test(nonce)) throw Error("nonce");
  const id = crypto.createHash("sha256").update("velvet/sentinel/cr1/ml-dsa-65\0")
    .update(raw).digest("hex");
  const msg = Buffer.from(JSON.stringify(["velvet-sentinel-s2", "cr6-ml-dsa-65",
    "observe", "founder", "bench", "client", id, "session", "status",
    "runtime-status", nonce]));
  if (!frame.equals(Buffer.concat([Buffer.from("VCR6Q"+nonce), msg]))) throw Error("context");
  return msg;
}

if (process.argv[2] === "--verify") {
  const v = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
  const der = Buffer.from(v.spki, "base64");
  const key = crypto.createPublicKey({key: der, format: "der", type: "spki"});
  const q = Buffer.from(v.request, "base64");
  const r = Buffer.from(v.response, "base64");
  const msg = challenge(q, der.subarray(-1952));
  if (key.asymmetricKeyType !== "ml-dsa-65" || r.length !== 3378 ||
      !r.subarray(0,69).equals(Buffer.concat([Buffer.from("VCR6R"), q.subarray(5,69)])) ||
      !crypto.verify(null, msg, key, r.subarray(69))) throw Error("fixture");
  process.exit(0);
}

const {publicKey, privateKey} = crypto.generateKeyPairSync("ml-dsa-65");
const der = publicKey.export({format:"der", type:"spki"});
const raw = der.subarray(-1952);
console.log(der.toString("base64"));
const lines = readline.createInterface({input: process.stdin});
lines.once("line", line => {
  const frame = Buffer.from(line, "base64");
  const sig = crypto.sign(null, challenge(frame, raw), privateKey);
  console.log(Buffer.concat([Buffer.from("VCR6R"), frame.subarray(5,69), sig]).toString("base64"));
  lines.close();
});
