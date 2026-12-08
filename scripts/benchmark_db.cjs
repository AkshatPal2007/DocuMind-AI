// Offline runner for the same migrations and scoped RPC as the public API.
const { database, owner } = require('./eval_retrieval.cjs');
const { readFileSync } = require('node:fs');
const { performance } = require('node:perf_hooks');

async function main() {
  const input = JSON.parse(readFileSync(0, 'utf8'));
  const db = await database();
  try {
    await db.exec('set role service_role');
    for (const [name, doc] of Object.entries(input.documents)) {
      await db.query('select rag_put_document($1,$2,$3,$4,$5,null,$6)', [
        owner, name, doc.hash, doc.size, doc.pages, JSON.stringify(doc.chunks),
      ]);
    }
    await db.exec(`reset role; set role authenticated; set request.jwt.claim.sub = '${owner}'`);
    const results = [];
    for (const item of input.cases) {
      const start = performance.now();
      const { rows } = await db.query('select * from rag_search_windows($1,null,null,$2,$3,$4)',
        [item.question, item.scope, item.k, item.anchors]);
      results.push({ rows, ms: performance.now() - start });
    }
    process.stdout.write(JSON.stringify(results));
  } finally {
    await db.close();
  }
}
main().catch(err => { console.error(err); process.exitCode = 1; });
