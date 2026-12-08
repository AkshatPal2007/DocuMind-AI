const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { createRequire } = require('node:module');
const { join, resolve } = require('node:path');

const load = process.argv[2] ? createRequire(resolve(process.argv[2], 'package.json')) : require;
const { PGlite } = load('@electric-sql/pglite');
const { vector } = load('@electric-sql/pglite-pgvector');

const owner = '00000000-0000-4000-8000-000000000001';
const otherOwner = '00000000-0000-4000-8000-000000000002';
const emptyOwner = '00000000-0000-4000-8000-000000000003';
const model = 'synthetic-vectors-v1';
const vectorAt = axis => JSON.stringify(Array.from({ length: 768 }, (_, index) => Number(index === axis)));

const warranty = 'The ZX‑201 is covered for exactly two years after delivery.';
const legacyWarranty = 'The ZX-200 warranty is four years. Warranty disputes follow the warranty policy.';
const returnLimit = 'No exchange is permitted after 72 hours.';
const encrypted = 'Customer records use AES at rest. Connections use TLS in transit.';
const reimbursement = 'We pay back eligible travel expenses within 30 days.';
const crowded = Array.from({ length: 43 }, (_, i) =>
  `The ZX-220 warranty applies to unit ${i}. See the ZX-220 warranty policy for warranty exceptions.`);

const cases = [
  { label: 'Lookalike model number and Unicode hyphen', query: 'What is the ZX-201 warranty?', anchors: ['zx-201'],
    axis: 0, k: 1, expected: [warranty] },
  { label: 'Identifier present only in the filename', query: 'What is the return window for LQ-410?',
    anchors: ['lq-410'], axis: 0, k: 1, expected: [returnLimit] },
  { label: 'Multi-document comparison after a crowded candidate list', query: 'Compare ZX-220 and ZX-221 warranty',
    anchors: ['zx-220', 'zx-221'], axis: 0, k: 2, expected: [crowded[0], 'The ZX-221 warranty lasts two years.'] },
  { label: 'Semantic-only paraphrase', query: 'How long until I am reimbursed?', anchors: [],
    axis: 2, k: 1, expected: [reimbursement] },
  { label: 'Scoped keyword-only question', query: 'Which connections use TLS?', anchors: [],
    file: 'security.txt', k: 1, expected: [encrypted] },
  { label: 'Original spelling still works', query: 'ZX-200', anchors: ['zx-200'],
    axis: 0, k: 1, expected: [legacyWarranty] },
];

async function database() {
  const db = new PGlite({ extensions: { vector } });
  await db.exec(`
      create role anon;
      create role authenticated;
      create role service_role bypassrls;
      create schema auth;
      create table auth.users(id uuid primary key);
      create function auth.uid() returns uuid language sql stable as
        $$ select nullif(current_setting('request.jwt.claim.sub', true), '')::uuid $$;
      grant usage on schema auth to authenticated;
      insert into auth.users values ('${owner}'), ('${otherOwner}'), ('${emptyOwner}');
    `);
    for (const file of ['001_hybrid_rag.sql', '002_evidence_retrieval.sql', '003_evidence_windows.sql']) {
      await db.exec(readFileSync(join(__dirname, '..', 'migrations', file), 'utf8'));
    }

  return db;
}

async function main() {
  const db = await database();
  try {
    const put = async (userId, name, entries) => db.query(
      'select public.rag_put_document($1,$2,$3,500,1,$4,$5)', [
        userId, name, 'a'.repeat(64), model,
        JSON.stringify(entries.map(([content, axis], position) => ({
          position, page: 1, content, embedding: vectorAt(axis),
        }))),
      ],
    );
    await db.exec('set role service_role');
    await put(owner, 'ZX-200 handbook.pdf', [[legacyWarranty, 0], [legacyWarranty, 0]]);
    await put(owner, 'product guide.pdf', [[warranty, 1]]);
    await put(owner, 'LQ-410.docx', [[returnLimit, 1]]);
    await put(owner, 'ZX-220 notes.txt', crowded.map(content => [content, 0]));
    await put(owner, 'ZX-221 guide.txt', [['The ZX-221 warranty lasts two years.', 1]]);
    await put(owner, 'security.txt', [[encrypted, 1]]);
    await put(owner, 'travel.txt', [[reimbursement, 2]]);
    await put(otherOwner, 'product guide.pdf', [['ZX-201 warranty is confidential.', 0]]);

    const reserve = (user, amount) => db.query('select rag_reserve_spend($1,$2,10,15) as ok', [user, amount])
      .then(result => result.rows[0].ok);
    assert.equal(await reserve(owner, 8), true);
    assert.equal(await reserve(owner, 3), false);
    assert.equal(await reserve(otherOwner, 8), false);
    assert.equal(await reserve(otherOwner, 7), true);
    assert.equal(await reserve(owner, 1), false);

    const save = (text, hash) => db.query('select rag_put_document($1,$2,$3,100,1,null,$4) as id',
      [owner, 'version.txt', hash, JSON.stringify([{ content: text, position: 0, page_offset: 0 }])])
      .then(result => result.rows[0].id);
    const hash = 'a'.repeat(64);
    const id = await save('version one', hash);
    const attach = (user, digest) => db.query('select rag_attach_embeddings($1,$2,$3,$4,$5) as ok',
      [user, id, digest, model, JSON.stringify([vectorAt(0)])]).then(result => result.rows[0].ok);
    assert.equal(await attach(otherOwner, hash), false);
    assert.equal(await attach(owner, hash), true);
    await save('version two', 'b'.repeat(64));
    assert.equal(await attach(owner, hash), false);

    const preflight = (userId, file, embeddingModel) => db.query(
      'select public.rag_prepare_query($1,$2,$3,10,20) as scope', [userId, file, embeddingModel],
    ).then(result => result.rows[0].scope);
    assert.deepEqual(await preflight(emptyOwner, null, model),
      { allowed: true, has_documents: false, has_embeddings: false });
    assert.deepEqual(await preflight(owner, 'security.txt', 'different-model'),
      { allowed: true, has_documents: true, has_embeddings: false });
    assert.deepEqual(await preflight(owner, 'security.txt', model),
      { allowed: true, has_documents: true, has_embeddings: true });

    await db.exec(`reset role; set role authenticated; set request.jwt.claim.sub = '${owner}'`);
    await assert.rejects(() => preflight(otherOwner, null, model), { code: '42501' });
    await assert.rejects(() => reserve(owner, 1), { code: '42501' });
    const search = async (test, revised) => {
      const embedding = test.axis === undefined ? null : vectorAt(test.axis);
      const parameters = [test.query, embedding, embedding ? model : null, test.file ?? null, test.k];
      const sql = revised
        ? 'select * from public.rag_search_evidence($1,$2,$3,$4,$5,$6)'
        : 'select * from public.rag_search($1,$2,$3,$4,$5)';
      const result = await db.query(sql, revised ? [...parameters, test.anchors] : parameters);
      return result.rows;
    };
    const results = [];
    for (const test of cases) {
      const baseline = await search(test, false);
      const revised = await search(test, true);
      const countHits = rows => test.expected.filter(text => rows.some(row => row.content === text)).length;
      const windows = await db.query('select * from rag_search_windows($1,$2,$3,$4,$5,$6)',
        [test.query, test.axis === undefined ? null : vectorAt(test.axis), model, test.file ?? null, test.k, test.anchors]);
      const centers = windows.rows.map(row => row.pieces.find(piece => piece.position === row.center_pos));
      assert.equal(countHits(centers), test.expected.length, test.label);
      assert.ok(windows.rows.every(row => row.pieces.every(piece => !piece.content.includes('confidential'))));
      results.push({ scenario: test.label, k: test.k, baseline: countHits(baseline),
        revised: countHits(revised), expected: test.expected.length });
    }
    console.table(results);
    const totals = Object.fromEntries(['baseline', 'revised', 'expected'].map(key =>
      [key, results.reduce((sum, result) => sum + result[key], 0)]));
    console.log(`Expected passages retrieved: baseline ${totals.baseline}/${totals.expected}, revised ${totals.revised}/${totals.expected}`);
    assert.equal(totals.revised, totals.expected);

    const samePage = await search({ query: 'ZX-200', anchors: ['zx-200'], file: 'ZX-200 handbook.pdf', k: 5 }, true);
    assert.equal(samePage.length, 1);
    assert.equal(samePage[0].content, legacyWarranty);
    const scoped = await search({ ...cases[0], file: 'product guide.pdf', k: 5 }, true);
    assert.deepEqual(scoped.map(row => row.content), [warranty]);
    await db.exec(`set request.jwt.claim.sub = '${otherOwner}'`);
    assert.deepEqual((await search(cases[0], true)).map(row => row.content), ['ZX-201 warranty is confidential.']);
  } finally {
    await db.close();
  }
}

module.exports = { database, owner };
if (require.main === module) main().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
