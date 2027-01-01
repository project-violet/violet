import assert from 'node:assert/strict';
import { once } from 'node:events';
import { mkdtempSync, rmSync, renameSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import Database from 'better-sqlite3';
import express from 'express';
import { tagMapRouter } from './tag-map.js';
import { closeTagMap, openTagMap } from '../services/tag-map.js';

test('tag map API with a replaceable, read-only index', async (t) => {
  const dir = mkdtempSync(join(tmpdir(), 'violet-atlas-'));
  const original = {
    TAG_MAP_DB_PATH: process.env.TAG_MAP_DB_PATH,
    DATA_DB_PATH: process.env.DATA_DB_PATH,
    TAG_WORKS_DB_PATH: process.env.TAG_WORKS_DB_PATH,
    TAG_EXPLORE_DB_PATH: process.env.TAG_EXPLORE_DB_PATH,
  };
  delete process.env.TAG_WORKS_DB_PATH;
  delete process.env.TAG_EXPLORE_DB_PATH;
  const index = (process.env.TAG_MAP_DB_PATH = join(dir, 'atlas.sqlite'));
  const catalog = (process.env.DATA_DB_PATH = join(dir, 'catalog.sqlite'));
  const app = express();
  app.use(express.json());
  app.use('/api/tag-map', tagMapRouter);
  const server = app.listen(0, '127.0.0.1');
  t.after(() => {
    server.close();
    closeTagMap();
    for (const [key, value] of Object.entries(original)) {
      if (value === undefined) delete process.env[key];
      else process.env[key] = value;
    }
    rmSync(dir, { recursive: true, force: true });
  });
  await once(server, 'listening');
  const { port } = server.address() as { port: number };
  const taste = (ids: unknown) => fetch('http://127.0.0.1:' + port + '/api/tag-map/taste', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ids }),
  });
  const get = (path: string) => fetch('http://127.0.0.1:' + port + '/api/tag-map/' + path);
  const json = async (path: string) => {
    const res = await get(path);
    assert.equal(res.status, 200);
    return res.json();
  };
  await t.test('missing files hide the tab and disable requests', async () => {
    assert.deepEqual(await json('status'), { available: false });
    assert.equal((await get('map')).status, 503);
  });
  const data = new Database(catalog);
  data.exec(`
    CREATE TABLE HitomiColumnModel(Id INTEGER PRIMARY KEY, Title, Tags, Language, ExistOnHitomi);
    WITH RECURSIVE ids(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM ids WHERE i<30)
    INSERT INTO HitomiColumnModel SELECT i,'Test '||i,
      CASE WHEN i=28 THEN '|male:hide me|' END,
      CASE WHEN i=29 THEN 'english' ELSE 'korean' END,
      i<>30 FROM ids;`);
  data.close();
  function publish(version: number) {
    const path = join(dir, 'stage.sqlite');
    const map = new Database(path);
    map.exec(`
      PRAGMA user_version=1;
      CREATE TABLE atlas(id INTEGER PRIMARY KEY,payload);
      CREATE TABLE related(tag INTEGER PRIMARY KEY,links);
      CREATE TABLE posting(tag,work,PRIMARY KEY(tag,work));
      CREATE TABLE title(id INTEGER PRIMARY KEY,name);
      INSERT INTO related VALUES(0,'[[1,3]]');
      WITH RECURSIVE ids(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM ids WHERE i<31)
      INSERT INTO posting SELECT 0,i FROM ids;
      INSERT INTO title SELECT work,'Test '||work FROM posting;`);
    map.prepare('INSERT INTO atlas VALUES(1,?)').run(JSON.stringify({ version }));
    map.close();
    renameSync(path, index);
  }
  publish(1);
  const filter = 'language=korean&exclude=male%3Ahide_me&exclude=Test_27';
  await t.test('index is read-only and refreshed after atomic publication', async () => {
    assert.deepEqual(await json('status'), { available: true });
    assert.deepEqual(await json('map'), { version: 1 });
    assert.throws(() => openTagMap()!.exec('DELETE FROM catalog.HitomiColumnModel'), /readonly/);
    publish(2);
    assert.deepEqual(await json('map'), { version: 2 });
  });
  await t.test('tag zero, language, exclusions, hidden works and exclusive cursor', async () => {
    const pg = await json('works?tag=0&' + filter);
    assert.deepEqual(pg.links, [[1, 3]]);
    assert.equal(pg.articles.length, 24);
    assert.equal(pg.articles[0].Id, 26);
    assert.equal(pg.next, 3);
    const rest = await json('works?tag=0&before=' + pg.next + '&' + filter);
    assert.deepEqual(
      rest.articles.map((a: { Id: number }) => a.Id),
      [2, 1],
    );
    assert.equal(rest.next, null);
    assert.equal((await json('works?tag=0')).articles[0].Id, 29);
  });
  await t.test('substring and id search use the same catalog filters', async () => {
    assert.equal((await json('titles?q=tESt&' + filter))[0].Id, 26);
    assert.deepEqual(await json('titles?q=%2329&' + filter), []);
    assert.deepEqual(await json('titles?q=%2329'), [{ Id: 29, Title: 'Test 29' }]);
    assert.deepEqual(await json('titles?q=%25'), []);
  });
  await t.test('invalid inputs', async () => {
    for (const path of [
      'works?tag=-1', 'works?tag=0&before=abc', 'works?tag=0&language=xx', 'titles?q=',
      'work', 'work?id=0', 'work?id=1.5', 'work?id=1&id=2', 'work?id=1&exclude[x]=y&language=xx',
    ]) {
      assert.equal((await get(path)).status, 400);
    }
    assert.equal((await get('works?tag=999')).status, 404);
  });
  await t.test('optional databases can be added without restarting the map', async () => {
    assert.equal((await taste([1])).status, 503);
    assert.equal((await get('work?id=1')).status, 503);
    const works = new Database(join(dir, 'works.sqlite'));
    works.exec(`
      CREATE TABLE work(id INTEGER PRIMARY KEY);
      INSERT INTO work VALUES(1),(2),(3),(27),(28),(29),(30);
      CREATE TABLE tag(id INTEGER PRIMARY KEY, name);
      INSERT INTO tag VALUES(0,'A'),(1,'B'),(2,'C');
      CREATE TABLE assignment(work,tag,hits,PRIMARY KEY(work,tag));
      INSERT INTO assignment VALUES(1,0,8),(1,1,3),(1,2,6),(2,0,1),(2,1,2),
        (27,0,1),(28,0,1),(29,0,1),(30,0,1);`);
    works.close();
    const map = new Database(index);
    map.exec('INSERT INTO posting VALUES(1,1),(2,1),(1,2)');
    map.close();
    assert.deepEqual(await json('status'), { available: true, taste: true });
    assert.equal((await get('work?id=1')).status, 503);
    const rec = new Database(join(dir, 'explore.sqlite'));
    rec.exec(`
      CREATE TABLE tag(id INTEGER PRIMARY KEY, name, works);
      INSERT INTO tag VALUES(0,'A',25),(1,'B',2),(2,'C',1);
      CREATE TABLE work(id INTEGER PRIMARY KEY,tags);
      INSERT INTO work VALUES(1,3);
      CREATE TABLE recommendations(source,mode,position,candidate,score,shared);
      INSERT INTO recommendations VALUES(1,'mix65',3,2,0.6,2),(1,'mix65',1,29,0.98,1),
        (1,'mix65',2,28,0.7,1),(1,'mix65',4,27,0.45,1),(1,'mix65',5,30,0.4,1),
        (1,'mix65',6,1,0.3,3),(1,'mix65',11,2,0.1,2),(1,'svd',1,2,0.95,2);`);
    rec.close();
    assert.deepEqual(await json('status'), { available: true, workDetails: true, taste: true });
    assert.throws(() => openTagMap()!.exec('DELETE FROM ocr.assignment'), /readonly/);
    assert.throws(() => openTagMap()!.exec('DELETE FROM rec.work'), /readonly/);
  });
  await t.test('taste counts distinct OCR works, including tagless works in the denominator', async () => {
    const res = await taste([1, 2, 1, 3, 999]);
    assert.equal(res.headers.get('Cache-Control'), 'private, no-store');
    assert.deepEqual(await res.json(), { population: 7, matched: 3, counts: [[0, 2], [1, 2], [2, 1]] });
    assert.deepEqual(await (await taste([])).json(), { population: 7, matched: 0, counts: [] });
    for (const ids of [null, {}, ['1'], [0], [1.1], [-1], [4294967296], Array(4097).fill(1)]) {
      assert.equal((await taste(ids)).status, 400);
    }
  });
  await t.test('returns every tag, preserves mix65 rank and score, sorts shared tags by rarity', async () => {
    const work = await json('work?id=1&' + filter);
    assert.deepEqual(work.tags, [{ id: 0, hits: 8 }, { id: 2, hits: 6 }, { id: 1, hits: 3 }]);
    assert.deepEqual(work.neighbors, [{ Id: 2, Title: 'Test 2', rank: 3, score: 0.6, shared: [1, 0] }]);
    const all = await json('work?id=1');
    assert.deepEqual(all.neighbors.map((n: { Id: number }) => n.Id), [29, 28, 2, 27]);
  });
  await t.test('a direct work link respects visibility, language and exclusions', async () => {
    for (const id of [27, 28, 29, 30, 999]) {
      assert.equal((await get('work?id=' + id + '&' + filter)).status, 404);
    }
  });
  await t.test('an incompatible or removed optional index leaves the base map available', async () => {
    const other = new Database(join(dir, 'other.sqlite'));
    other.exec('CREATE TABLE unrelated(id INTEGER PRIMARY KEY)');
    other.close();
    renameSync(join(dir, 'other.sqlite'), join(dir, 'explore.sqlite'));
    assert.deepEqual(await json('status'), { available: true, taste: true });
    assert.equal((await get('work?id=1')).status, 503);
    rmSync(join(dir, 'explore.sqlite'));
    assert.deepEqual(await json('map'), { version: 2 });
  });
});
