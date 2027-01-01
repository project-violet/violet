import { createHash } from 'node:crypto';
import { once } from 'node:events';
import assert from 'node:assert/strict';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import Database from 'better-sqlite3';
import express from 'express';
import type { ArtistEntry, MapSearchPage } from '@violet-web/shared';
import { tagMapRouter } from './tag-map.js';
import { closeTagMap } from '../services/tag-map.js';

test('mixed tag / group search', async t => {
  const dir = mkdtempSync(join(tmpdir(), 'violet-search-'));
  const before = { ...process.env };
  process.env.DATA_DB_PATH = join(dir, 'catalog.sqlite');
  process.env.TAG_MAP_DB_PATH = join(dir, 'tag-map.sqlite');
  process.env.TAG_SEARCH_DB_PATH = join(dir, 'tag-search.sqlite');
  delete process.env.TAG_WORKS_DB_PATH;
  delete process.env.TAG_EXPLORE_DB_PATH;
  const app = express();
  app.use(express.json());
  app.use('/api/tag-map', tagMapRouter);
  const server = app.listen(0, '127.0.0.1');
  t.after(() => {
    server.close();
    closeTagMap();
    for (const key of ['DATA_DB_PATH','TAG_MAP_DB_PATH','TAG_SEARCH_DB_PATH','TAG_WORKS_DB_PATH','TAG_EXPLORE_DB_PATH']) {
      if (before[key] === undefined) delete process.env[key];
      else process.env[key] = before[key];
    }
    rmSync(dir, { recursive: true, force: true });
  });
  await once(server, 'listening');
  const { port } = server.address() as {port:number};
  const url = 'http://127.0.0.1:' + port + '/api/tag-map/';
  const ids = Array.from({length: 31}, (_, i) => i+1);
  // 1: A+B, 2: B+C, 3: A+C, 4: C, remainder: A. Group 0 contains A and B.
  const terms = [[0,2,...ids.slice(4).map(id=>id-1)], [0,1], [1,2,3]];
  const payload = JSON.stringify({
    points: terms.map((post, i) => [String(i),post.length,Number(i===2),0,0]),
    groups: [{members:[0,1]},{members:[2]}],
  });
  const map = new Database(process.env.TAG_MAP_DB_PATH);
  map.exec("PRAGMA user_version=1; CREATE TABLE atlas(id INTEGER PRIMARY KEY,payload); CREATE TABLE related(tag INTEGER PRIMARY KEY,links); INSERT INTO related VALUES(0,'[]'),(1,'[]'),(2,'[]')");
  map.prepare('INSERT INTO atlas VALUES(1,?)').run(payload);
  map.close();
  const cat = new Database(process.env.DATA_DB_PATH);
  cat.exec('CREATE TABLE HitomiColumnModel(Id INTEGER PRIMARY KEY,Language,Tags,ExistOnHitomi)');
  for (const id of ids) cat.prepare('INSERT INTO HitomiColumnModel VALUES(?,?,?,?)')
    .run(id, id===30 ? 'english' : 'korean', id===29 ? '|skip|' : '', id===31 ? 0 : 1);
  cat.exec(`ALTER TABLE HitomiColumnModel ADD COLUMN Artists;
    ALTER TABLE HitomiColumnModel ADD COLUMN Published;
    ALTER TABLE HitomiColumnModel ADD COLUMN Title;
    UPDATE HitomiColumnModel SET Title='Work '||Id;
    UPDATE HitomiColumnModel SET Artists='|unknown|';
    UPDATE HitomiColumnModel SET Artists='|A|' WHERE Id IN (1,2,3,29,30,31);
    UPDATE HitomiColumnModel SET Artists='|a|A|B|' WHERE Id=1;
    UPDATE HitomiColumnModel SET Artists='|B|' WHERE Id IN (4,5);
    UPDATE HitomiColumnModel SET Artists='|AA|' WHERE Id IN (6,7,8);
    UPDATE HitomiColumnModel SET Artists='|D|' WHERE Id IN (9,10,11);
    UPDATE HitomiColumnModel SET Published='2025-07-05 16:00:00' WHERE Id=1;
    UPDATE HitomiColumnModel SET Published=638396640000000000 WHERE Id=2;
    INSERT INTO HitomiColumnModel(Id,Artists) VALUES(1000,'|AA|')`);
  cat.close();
  const ocr = new Database(join(dir, 'works.sqlite'));
  ocr.exec('CREATE TABLE work(id INTEGER PRIMARY KEY); CREATE TABLE assignment(work,tag,hits,PRIMARY KEY(work,tag));');
  for (const id of ids) ocr.prepare('INSERT INTO work VALUES(?)').run(id);
  terms.forEach((rows, tag) => {
    for (const row of rows) ocr.prepare('INSERT INTO assignment VALUES(?,?,1)').run(row + 1, tag);
  });
  ocr.close();
  const base = { tags:[0], groups:[], match:'any', sort:'similar', bookmarks:[], offset:0, exclude:[], language:'all', hideSaved:false };
  const post = (patch:object) => fetch(url+'search', {
    method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({...base,...patch}),
  });
  const query = async (patch:object) => {
    const result = await post(patch);
    assert.equal(result.status, 200);
    assert.equal(result.headers.get('cache-control'), 'private, no-store');
    return await result.json() as MapSearchPage;
  };
  const hits = (result:MapSearchPage) => result.items.map(item=>item.article.Id);
  assert.equal((await post({})).status,503);
  const search = new Database(process.env.TAG_SEARCH_DB_PATH);
  search.exec('PRAGMA user_version=1; CREATE TABLE metadata(digest,works,dimensions); CREATE TABLE arrays(name TEXT PRIMARY KEY,data BLOB)');
  search.prepare('INSERT INTO metadata VALUES(?,?,2)').run(createHash('sha256').update(payload).digest('hex'),ids.length);
  const blob = search.prepare('INSERT INTO arrays VALUES(?,?)');
  const unit = 1/Math.sqrt(2);
  for(const [key, data] of Object.entries({
    ids:new Uint32Array(ids), postings:new Uint32Array(terms.flat()),
    idf:new Float32Array([1,1,1]), projection:new Float32Array([1,0,1,0,0,1]),
    inv_norm:new Float32Array(ids.map(id=>id<=3 ? unit : 1)),
    dense:new Float32Array(ids.flatMap(id=>id===2||id===3 ? [unit,unit] : id===4 ? [0,1] : [1,0])),
  })) blob.run(key,Buffer.from(data.buffer));
  search.close();
  await t.test('exact union, intersection, deduplication and explanatory tags', async () => {
    assert.equal((await query({tags:[0,1]})).total,29);
    const both = await query({tags:[0,1,0],match:'all'});
    assert.deepEqual(hits(both),[1]);
    assert.equal(both.items[0].matched,2);
    assert.deepEqual(both.items[0].evidence,[0,1]);
    assert.equal((await query({tags:[0,1,2],match:'all'})).total,0);
  });
  await t.test('group counts once, favors several members, mixes with tags and other groups', async () => {
    const group = await query({tags:[],groups:[0,0]});
    assert.equal(group.total,29);
    assert.equal(hits(group)[0],1);
    assert.equal(group.items[0].matched,1);
    for(const conditions of [{tags:[],groups:[0,1]}, {tags:[2],groups:[0]}]) {
      const both = await query({...conditions,match:'all'});
      assert.deepEqual(hits(both).sort(),[2,3]);
      assert.ok(both.items.every(item=>item.matched===2));
    }
  });
  await t.test('profile reranking, fallback and bookmark exclusion are independent', async () => {
    const ordinary = await query({tags:[1]});
    const custom = await query({tags:[1],sort:'personal',bookmarks:[4,4]});
    assert.equal(custom.personalized,true);
    assert.notEqual(custom.items[0].score, ordinary.items[0].score);
    assert.equal(hits(custom)[0],2);
    assert.deepEqual(hits(await query({tags:[1],hideSaved:true,bookmarks:[2,2]})),[1]);
    const fallback = await query({tags:[1],sort:'personal',bookmarks:[999]});
    assert.equal(fallback.personalized,false);
    assert.deepEqual(hits(fallback),hits(ordinary));
  });
  await t.test('visible catalog rows, exclusions, newest first and stable pages', async () => {
    const opts = {language:'korean',exclude:['tag:skip'],sort:'latest'};
    const first = await query(opts);
    assert.equal(first.total,26);
    assert.equal(first.next,24);
    const second = await query({...opts,offset:first.next});
    assert.equal(second.next,null);
    assert.deepEqual([...hits(first),...hits(second)],ids.slice(0,28).filter(id=>id!==2 && id!==4).reverse());
  });
  await t.test('artist directory, exact coauthors, year formats, missing artists and filters', async () => {
    const opts = { language:'korean', exclude:['tag:skip'], bookmarks:[] };
    const artists = (patch:object) => fetch(url+'artists', {
      method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({...opts,...patch}),
    });
    assert.equal((await (await fetch(url+'status')).json()).artists, true);
    const directory = await artists({});
    assert.equal(directory.headers.get('cache-control'), 'private, no-store');
    assert.deepEqual((await directory.json()).directory.map((a:ArtistEntry) => [a.name,a.count]), [['a',3],['aa',3],['b',3],['d',3]]);
    const data = await (await artists({artist:'A'})).json();
    assert.equal(data.profile.matched, 3);
    assert.deepEqual(data.profile.counts, [[0,2],[1,2],[2,2]]);
    assert.deepEqual(data.profile.years.map((y:{year:number})=>y.year), [2025,2024]);
    assert.ok(data.suggestions.every((a:ArtistEntry) => a.name !== 'a'));
    const filtered = await (await artists({artist:'a',year:2024})).json();
    assert.equal(filtered.profile.matched, 1);
    assert.deepEqual(filtered.profile.counts, [[1,1],[2,1]]);
    assert.equal((await (await artists({artist:'a',language:'all',exclude:[]})).json()).profile.matched, 5);
    assert.equal((await (await artists({artist:'missing'})).json()).profile, undefined);
    const fresh = await (await artists({bookmarks:[1,1,1000]})).json();
    assert.deepEqual(fresh.suggestions.map((a:ArtistEntry) => a.name), ['d']);
    assert.equal((await (await artists({})).json()).hasTaste, false);
    for(const patch of [{year:2020},{artist:'a',year:'2020'},{artist:[]},{artist:' '},{bookmarks:[0]}]){
      assert.equal((await artists(patch)).status,400);
    }
    const plain = { ...opts, artist:'a', tags:[] };
    assert.deepEqual(hits(await query(plain)), [3,2,1]);
    assert.deepEqual(hits(await query({...plain,year:2024})), [2]);
    assert.deepEqual(hits(await query({...plain,artist:'missing'})), []);
    assert.deepEqual(hits(await query({...plain,tags:[2],groups:[0],match:'all',hideSaved:true,bookmarks:[2]})), [3]);
    assert.deepEqual(hits(await query({...plain,artist:'b',tags:[0],sort:'latest'})), [5,1]);
  });
  await t.test('artist recommendations exclude the whole byline and require shared tags, even for one year', async () => {
    const opts = { artist:'A', year:2025, similarToArtist:true, tags:[] };
    const result = await query(opts);
    // The 2025 source has tags A and B. Works 29 and 30 have tag A but the same author.
    // The unknown byline and the single unrelated C work cannot be recommended.
    assert.deepEqual(hits(result), [11,10,9,8,7,6,5]);
    assert.ok(result.items.every(w => w.score > 0 && w.score <= 1 && w.matched === 0));
    assert.deepEqual(result.items[0].evidence, [0]);
    assert.deepEqual(hits(await query({...opts, year:2024})), [4]);
    assert.deepEqual(hits(await query({...opts, year:2021})), []);
    assert.deepEqual(hits(await query({...opts, artist:'missing'})), []);
    // Work 1 also credits B. It must never be suggested for B.
    assert.ok(!hits(await query({...opts,artist:'b',year:undefined})).includes(1));
    assert.deepEqual(hits(await query({...opts, exclude:['artist:aa'], hideSaved:true, bookmarks:[11,9]})), [10,5]);
    assert.deepEqual(hits(await query({...opts, tags:[1], groups:[0], match:'all'})), []);
    assert.deepEqual(hits(await query({...opts, tags:[1], groups:[0], match:'any', offset:5})), [6,5]);
    assert.equal((await query({...opts, sort:'personal',bookmarks:[2]})).personalized,true);
    assert.equal((await post({similarToArtist:true})).status,400);
    assert.equal((await post({...opts,similarToArtist:'yes'})).status,400);
  });
  await t.test('similar artist cards explain shared tags using the selected period', async () => {
    const res = await fetch(url+'artists', {
      method:'POST', headers:{'Content-Type':'application/json'},
      body:JSON.stringify({artist:'a',year:2025,language:'all',exclude:[],bookmarks:[]}),
    });
    const {suggestions} = await res.json();
    assert.ok(suggestions.length);
    for(const entry of suggestions) {
      assert.ok(entry.name === 'aa' || entry.name === 'd');
      assert.deepEqual(entry.shared,[0]);
      const ids = entry.name === 'aa' ? [8,7,6] : [11,10,9];
      assert.deepEqual(entry.previews, ids.map(Id => ({ Id, Title:'Work '+Id })));
    }
  });
  await t.test('artist previews omit joint credits and respect catalog filters', async () => {
    // B shares work 1 with A. The remaining two works include one that better
    // reflects B's style and one with only the background tag.
    const res = await fetch(url+'artists', {
      method:'POST', headers:{'Content-Type':'application/json'},
      body:JSON.stringify({artist:'a',year:2024,language:'korean',exclude:['tag:skip'],bookmarks:[]}),
    });
    const { suggestions } = await res.json();
    const b = suggestions.find((entry:ArtistEntry) => entry.name === 'b');
    assert.deepEqual(b.previews, [{Id:4,Title:'Work 4'}, {Id:5,Title:'Work 5'}]);
    const filtered = await fetch(url+'artists', {
      method:'POST', headers:{'Content-Type':'application/json'},
      body:JSON.stringify({artist:'a',year:2024,language:'korean',exclude:['artist:b'],bookmarks:[]}),
    });
    assert.ok(!(await filtered.json()).suggestions.some((entry:ArtistEntry) => entry.name === 'b'));
  });
  await t.test('yearly tags favor changes relative to the artist over recurring tags', async () => {
    const request = async (year?:number) => {
      const res = await fetch(url+'artists', {
        method:'POST', headers:{'Content-Type':'application/json'},
        body:JSON.stringify({artist:'a', language:'all', exclude:[], bookmarks:[], year}),
      });
      return (await res.json()).profile.years;
    };
    const years = await request();
    assert.deepEqual(years, await request(2025));
    // A appears in four works, B in two. Both occur in the one 2025 work.
    assert.deepEqual(years[0].tags, [1,0]);
  });
  await t.test('similar artists show up to six distinct covers in rank order', async () => {
    closeTagMap();
    const catalog = new Database(process.env.DATA_DB_PATH!);
    const assign = catalog.prepare('UPDATE HitomiColumnModel SET Artists=? WHERE Id BETWEEN 12 AND 28');
    try {
      assign.run('|AA|');
      const res = await fetch(url+'artists', {
        method:'POST', headers:{'Content-Type':'application/json'},
        body:JSON.stringify({artist:'a',year:2025,language:'all',exclude:[],bookmarks:[]}),
      });
      assert.equal(res.status, 200);
      const { suggestions } = await res.json();
      const aa = suggestions.find((entry:ArtistEntry) => entry.name === 'aa');
      assert.deepEqual(aa.previews.map((work:{Id:number}) => work.Id), [28,27,26,25,24,23]);
    } finally {
      closeTagMap();
      assign.run('|unknown|');
      catalog.close();
    }
  });
  await t.test('invalid requests and a mismatched snapshot do not leak results', async () => {
    for(const patch of [{tags:[]},{tags:[3]},{groups:[9]},{tags:[-1]},{bookmarks:['1']},{sort:'invalid'},{match:'OR'},{offset:-1}]) {
      assert.equal((await post(patch)).status,400);
    }
    closeTagMap();
    const stale = new Database(process.env.TAG_SEARCH_DB_PATH);
    stale.exec("UPDATE metadata SET digest='stale'");
    stale.close();
    assert.equal((await post({})).status,503);
    assert.deepEqual(await (await fetch(url+'status')).json(),{available:true,taste:true});
  });
});
