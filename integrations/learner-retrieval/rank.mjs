// One local model is shared; each search builds its own authorized in-memory table.
import { createRequire } from "node:module";
import { pathToFileURL } from "node:url";
import { createInterface } from "node:readline";
import { createHash } from "node:crypto";
import { basename, dirname } from "node:path";
const require = createRequire(
  new URL("../anythingllm/package.json", import.meta.url),
);
const { pipeline, env } = await import(
  pathToFileURL(require.resolve("@xenova/transformers")).href
);
const lance = require("@lancedb/lancedb");
env.allowRemoteModels = false;
env.localModelPath = dirname(process.argv[2]);
const encoder = await pipeline("feature-extraction", basename(process.argv[2]), {
  quantized: true,
  local_files_only: true,
});
const options = { pooling: "mean", normalize: true };
// Cache only content-addressed vectors. A cache entry can participate in a search only
// when the host supplies the same passage again for that account. No text is retained.
const vectors = new Map();
const hash = (text) => createHash("sha256").update(text).digest("hex");
async function rank({ query, passages, scope }) {
  const [q] = (await encoder("query: " + query, options)).tolist();
  const chunks = [];
  for (const [index, text] of passages.entries()) {
    const chars = Array.from(text);
    for (let i = 0; i < chars.length; i += 320) {
      const part = chars.slice(i, i + 384).join("");
      chunks.push({ index, part, key: scope + ":" + hash(part) });
    }
  }
  const missing = chunks.filter((x) => !vectors.has(x.key));
  const fresh = new Map();
  for (let i = 0; i < missing.length; i += 12) {
    const batch = missing.slice(i, i + 12);
    const rows = (
      await encoder(
        batch.map((x) => "passage: " + x.part),
        options,
      )
    ).tolist();
    batch.forEach((x, j) => fresh.set(x.key, rows[j]));
  }
  const rows = chunks.map(({ index, key }) => ({
    index,
    vector: fresh.get(key) ?? vectors.get(key),
  }));
  for (const [key, vector] of fresh) {
    vectors.set(key, vector);
    if (vectors.size > 2048) vectors.delete(vectors.keys().next().value);
  }
  if (!rows.length) return [];
  const db = await lance.connect("memory://learner-search");
  try {
    const table = await db.createTable("passages", rows, { mode: "overwrite" });
    try {
      const matches = await table
        .vectorSearch(q)
        .distanceType("cosine")
        .limit(rows.length)
        .select(["index"])
        .toArray();
      // E5 scores are similarities, not probabilities of mastery. Calibrate this
      // floor with the multilingual retrieval fixtures when changing the encoder.
      return [
        ...new Set(
          matches
            .filter((row) => 1 - row._distance >= 0.8)
            .map((row) => Number(row.index)),
        ),
      ].slice(0, 40);
    } finally {
      table.close();
    }
  } finally {
    db.close();
  }
}
const input = createInterface({ input: process.stdin, crlfDelay: Infinity });
let idle;
for await (const line of input) {
  clearTimeout(idle);
  try {
    const payload = JSON.parse(line);
    if (payload.forget) {
      for (const key of vectors.keys())
        if (key.startsWith(payload.forget + ":")) vectors.delete(key);
    }
    const result = payload.forget ? [] : await rank(payload);
    process.stdout.write(JSON.stringify(result) + "\n");
  } catch {
    process.stdout.write("null\n");
  }
  idle = setTimeout(() => process.exit(0), 120000);
}
clearTimeout(idle);
