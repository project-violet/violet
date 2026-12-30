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
  const original = { TAG_MAP_DB_PATH: process.env.TAG_MAP_DB_PATH, DATA_DB_PATH: process.env.DATA_DB_PATH };
  const index = (process.env.TAG_MAP_DB_PATH = join(dir, 'atlas.sqlite'));
  const catalog = (process.env.DATA_DB_PATH = join(dir, 'catalog.sqlite'));
  const app = express();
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
    for (const path of ['works?tag=-1', 'works?tag=0&before=abc', 'works?tag=0&language=xx', 'titles?q=']) {
      assert.equal((await get(path)).status, 400);
    }
    assert.equal((await get('works?tag=999')).status, 404);
  });
});
