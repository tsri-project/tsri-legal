/**
 * Cloudflare Pages Function / Worker Backend (Hono + D1 + R2 + Workers AI + Vectorize)
 * โครงการวิจัย PRJ-TSRI-2569-001 (TOR-PROJ-001-2569)
 * Routes:
 * - GET  /api/health
 * - GET  /api/documents?category=&cluster=&role=&q=
 * - GET  /api/crosslist?cluster=
 * - GET  /api/chains24
 * - GET  /api/r2/list
 * - GET  /api/r2/file/*
 * - POST /api/r2/upload
 * - POST /api/ai/ingest-chunks
 * - POST /api/ai/query   (PDF RAG with R2 + Vectorize @cf/baai/bge-m3 + D1 + Workers AI)
 * - POST /api/evaluate-c1c2a
 */
import { Hono } from 'hono';
import { handle } from 'hono/cloudflare-pages';

type Bindings = {
  DB: D1Database;
  AI: any;
  VECTORIZE_INDEX: any;
  R2_VAULT: R2Bucket;
  PROJECT_CODE: string;
  TOR_REFERENCE: string;
  DRIVE_ROOT_URL: string;
};

const app = new Hono<{ Bindings: Bindings }>().basePath('/api');

app.get('/health', (c) => {
  return c.json({
    status: 'ok',
    project: c.env.PROJECT_CODE || 'PRJ-TSRI-2569-001',
    tor: c.env.TOR_REFERENCE || 'TOR-PROJ-001-2569',
    version: '6.5.0',
    r2Bound: Boolean(c.env.R2_VAULT),
    vectorizeBound: Boolean(c.env.VECTORIZE_INDEX),
    aiBound: Boolean(c.env.AI),
    engine: 'Cloudflare Pages Functions + D1 + R2 + Vectorize + Workers AI',
  });
});

// 1. Search Documents in Cloudflare D1
app.get('/documents', async (c) => {
  const category = c.req.query('category');
  const cluster = c.req.query('cluster');
  const q = c.req.query('q');

  let sql = 'SELECT * FROM documents WHERE 1=1';
  const params: any[] = [];

  if (category && category !== 'ALL') {
    sql += ' AND cat_num = ?';
    params.push(Number(category));
  }
  if (cluster && cluster !== 'ALL') {
    sql += ' AND clusters LIKE ?';
    params.push(`%${cluster}%`);
  }
  if (q) {
    sql += ' AND (tsri_f LIKE ? OR doc_id LIKE ? OR formal_title LIKE ? OR key_provisions LIKE ? OR legal_basis LIKE ?)';
    const pat = `%${q}%`;
    params.push(pat, pat, pat, pat, pat);
  }
  sql += ' ORDER BY seq ASC';

  const { results } = await c.env.DB.prepare(sql).bind(...params).all();
  return c.json({ count: results.length, results });
});

// 2. Get Cross-List 15 Items from D1
app.get('/crosslist', async (c) => {
  const cluster = c.req.query('cluster');
  let sql = 'SELECT * FROM crosslist_items';
  const params: any[] = [];
  if (cluster && cluster !== 'ALL') {
    sql += ' WHERE cluster LIKE ?';
    params.push(`%${cluster}%`);
  }
  sql += ' ORDER BY cl_code ASC';
  const { results } = await c.env.DB.prepare(sql).bind(...params).all();
  return c.json({ count: results.length, results });
});

// 2b. Get 24 Multi-Level Legal Linkage Chains from D1
app.get('/chains24', async (c) => {
  const { results } = await c.env.DB.prepare(
    'SELECT * FROM legal_chains_24 ORDER BY chain_id ASC'
  ).all();
  return c.json({ count: results.length, results });
});

// 3. Cloudflare R2 Document Vault Routes
app.get('/r2/list', async (c) => {
  if (!c.env.R2_VAULT) {
    return c.json({ error: 'R2_VAULT binding not configured' }, 500);
  }
  const prefix = c.req.query('prefix') || '';
  const listed = await c.env.R2_VAULT.list({ prefix, limit: 200 });
  const objects = listed.objects.map((o) => ({
    key: o.key,
    size: o.size,
    uploaded: o.uploaded,
    url: `/api/r2/file/${encodeURIComponent(o.key).replace(/%2F/g, '/')}`,
  }));
  return c.json({ count: objects.length, objects });
});

app.get('/r2/file/*', async (c) => {
  if (!c.env.R2_VAULT) {
    return c.text('R2_VAULT not configured', 500);
  }
  const key = decodeURIComponent(c.req.path.replace(/^\/api\/r2\/file\//, ''));
  const obj = await c.env.R2_VAULT.get(key);
  if (!obj) {
    return c.json({ error: 'File not found in R2', key }, 404);
  }
  const headers = new Headers();
  obj.writeHttpMetadata(headers);
  headers.set('Content-Type', headers.get('Content-Type') || 'application/pdf');
  headers.set('Content-Disposition', `inline; filename="${key.split('/').pop()}"`);
  headers.set('Cache-Control', 'public, max-age=3600');
  return new Response(obj.body, { headers });
});

app.post('/r2/upload', async (c) => {
  if (!c.env.R2_VAULT) {
    return c.json({ error: 'R2_VAULT binding not configured' }, 500);
  }
  const formData = await c.req.formData();
  const file = formData.get('file');
  if (!file || typeof file === 'string') {
    return c.json({ error: 'กรุณาแนบไฟล์ PDF ในฟิลด์ file' }, 400);
  }
  const docCode = String(formData.get('doc_code') || '').trim();
  const safeName = file.name.replace(/[^a-zA-Z0-9._-\u0E00-\u0E7F]/g, '_');
  const key = docCode ? `laws/${docCode}.pdf` : `uploads/${Date.now()}_${safeName}`;

  const buf = await file.arrayBuffer();
  await c.env.R2_VAULT.put(key, buf, {
    httpMetadata: { contentType: file.type || 'application/pdf' },
    customMetadata: {
      originalName: file.name,
      docCode: docCode || safeName,
      uploadedAt: new Date().toISOString(),
    },
  });

  // Optional: if client also sends extracted text chunks JSON, index into Vectorize
  let indexedCount = 0;
  const chunksRaw = formData.get('chunks_json');
  if (chunksRaw && typeof chunksRaw === 'string' && c.env.AI && c.env.VECTORIZE_INDEX) {
    try {
      const chunks = JSON.parse(chunksRaw) as Array<{ id: string; page: number; text: string }>;
      if (Array.isArray(chunks) && chunks.length > 0) {
        const batch = chunks.slice(0, 40);
        const embRes = await c.env.AI.run('@cf/baai/bge-m3', {
          text: batch.map((x) => x.text),
        });
        const vectors = batch.map((ch, i) => ({
          id: ch.id || `${docCode || safeName}_p${ch.page}_${i}`,
          values: embRes.data[i],
          metadata: {
            doc_code: docCode || safeName,
            r2_key: key,
            page: ch.page || 1,
            text: ch.text.slice(0, 900),
          },
        }));
        await c.env.VECTORIZE_INDEX.upsert(vectors);
        indexedCount = vectors.length;
      }
    } catch (_) {}
  }

  return c.json({
    status: 'uploaded',
    key,
    size: buf.byteLength,
    url: `/api/r2/file/${key}`,
    indexedChunks: indexedCount,
  });
});

// 4. Batch Ingest PDF Chunks into Vectorize (@cf/baai/bge-m3)
app.post('/ai/ingest-chunks', async (c) => {
  if (!c.env.AI || !c.env.VECTORIZE_INDEX) {
    return c.json({ error: 'Workers AI or Vectorize not bound' }, 500);
  }
  const body = await c.req.json<{
    chunks: Array<{ id: string; doc_code: string; r2_key: string; page: number; text: string }>;
  }>();
  const chunks = (body.chunks || []).slice(0, 30);
  if (chunks.length === 0) {
    return c.json({ error: 'No chunks provided' }, 400);
  }

  const embRes = await c.env.AI.run('@cf/baai/bge-m3', {
    text: chunks.map((x) => x.text),
  });

  const vectors = chunks.map((ch, i) => ({
    id: ch.id,
    values: embRes.data[i],
    metadata: {
      doc_code: ch.doc_code,
      r2_key: ch.r2_key,
      page: ch.page,
      text: ch.text.slice(0, 900),
    },
  }));

  await c.env.VECTORIZE_INDEX.upsert(vectors);
  return c.json({ status: 'ok', upserted: vectors.length });
});

// 5. Hybrid PDF RAG Query (Vectorize @cf/baai/bge-m3 + D1 + R2 + Workers AI)
app.post('/ai/query', async (c) => {
  const body = await c.req.json<{ query: string; roleTier?: string; ratio?: string }>();
  const userQuery = (body.query || '').trim();
  const roleTier = body.roleTier || 'ALL';
  const ratio = body.ratio || '30:70';

  if (!userQuery) {
    return c.json({ error: 'กรุณาระบุคำถามข้อกฎหมายหรือกระบวนงาน' }, 400);
  }

  // 5a. Semantic Vector Search on PDF Chunks (Vectorize)
  let pdfHits: any[] = [];
  if (c.env.AI && c.env.VECTORIZE_INDEX) {
    try {
      const qEmb = await c.env.AI.run('@cf/baai/bge-m3', { text: [userQuery] });
      const vecRes = await c.env.VECTORIZE_INDEX.query(qEmb.data[0], {
        topK: 6,
        returnMetadata: 'all',
      });
      pdfHits = (vecRes?.matches || []).map((m: any) => ({
        score: m.score,
        doc_code: m.metadata?.doc_code || '',
        page: m.metadata?.page || 1,
        r2_key: m.metadata?.r2_key || '',
        r2_url: m.metadata?.r2_key ? `/api/r2/file/${m.metadata.r2_key}` : '',
        text: m.metadata?.text || '',
      }));
    } catch (_) {}
  }

  // 5b. Keyword Fallback in D1 documents
  let matchedDocs: any[] = [];
  if (c.env.DB) {
    try {
      const pat = `%${userQuery}%`;
      const { results } = await c.env.DB.prepare(
        `SELECT tsri_f, doc_id, formal_title, legal_basis, key_provisions, url
         FROM documents
         WHERE formal_title LIKE ? OR key_provisions LIKE ? OR legal_basis LIKE ? OR tsri_f LIKE ?
         LIMIT 5`
      )
        .bind(pat, pat, pat, pat)
        .all();
      matchedDocs = results || [];
    } catch (_) {}
  }

  const pdfContext = pdfHits
    .map(
      (h, idx) =>
        `[PDF #${idx + 1}: ${h.doc_code} หน้า ${h.page} (score ${Number(h.score || 0).toFixed(2)})]\n${h.text}`
    )
    .join('\n\n');

  const d1Context = matchedDocs
    .map(
      (d: any) =>
        `[${d.tsri_f} / ${d.doc_id}] ${d.formal_title}\n- ฐานอำนาจ: ${d.legal_basis}\n- สาระสำคัญ: ${d.key_provisions}`
    )
    .join('\n\n');

  const systemPrompt = `คุณคือระบบ AI ผู้ช่วยสืบค้นและวินิจฉัยข้อกฎหมายของสำนักงานคณะกรรมการส่งเสริมวิทยาศาสตร์ วิจัยและนวัตกรรม (สกสว.)
กฎเหล็ก:
1. ตอบเป็นภาษาไทยที่ชัดเจน กระชับ อ้างอิงจากเนื้อหา PDF ฉบับจริงและฐานข้อมูล สกสว. ที่ให้มาเท่านั้น
2. ระบุรหัสเอกสาร (เช่น LAW-NSC-001-2562, LAW-REL-004-2564) และเลขหน้าจาก PDF ให้ชัดเจน
3. แยกแยะขอบเขตอำนาจระหว่าง สภานโยบายฯ, กสว. (ม.44), อนก.สกสว. (ม.47) และผู้อำนวยการ สกสว. (ม.50) รวมถึงการแยกเงินสำนักงาน (ม.45) ออกจากเงินกองทุน ววน. (ม.55)

บริบทจาก PDF ในคลัง R2 (Vectorize RAG):
${pdfContext || '(ไม่มีข้อมูลจาก Vectorize)'}

บริบทจากทะเบียนเอกสาร D1:
${d1Context || '(ไม่มีข้อมูลเพิ่มเติมจาก D1)'}`;

  let aiAnswer = '';
  if (c.env.AI) {
    const response = await c.env.AI.run('@cf/meta/llama-3.1-8b-instruct', {
      messages: [
        { role: 'system', content: systemPrompt },
        { role: 'user', content: userQuery },
      ],
      temperature: 0.2,
      max_tokens: 1024,
    });
    aiAnswer = response.response;
  } else {
    aiAnswer = pdfContext || d1Context || 'ไม่พบข้อมูลที่ตรงกับคำถาม';
  }

  return c.json({
    query: userQuery,
    roleTier,
    ratio,
    answer: aiAnswer,
    pdfCitations: pdfHits,
    citations: matchedDocs,
  });
});

// 6. Save Phase 3 C1 / C2 / A Field Evaluation Record to D1
app.post('/evaluate-c1c2a', async (c) => {
  const body = await c.req.json<{
    q_code: string;
    c1_status: string;
    c2_status: string;
    a_status: string;
    gap_type: string;
    evidence_note: string;
  }>();

  await c.env.DB.prepare(
    `INSERT INTO c1c2a_evaluations (q_code, c1_status, c2_status, a_status, gap_type, evidence_note, evaluated_at)
     VALUES (?, ?, ?, ?, ?, ?, datetime('now'))`
  )
    .bind(
      body.q_code,
      body.c1_status,
      body.c2_status,
      body.a_status,
      body.gap_type,
      body.evidence_note || ''
    )
    .run();

  return c.json({ status: 'saved', q_code: body.q_code });
});

export const onRequest = handle(app);
