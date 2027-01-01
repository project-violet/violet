// Run without arguments for a small fixture, or with the local map HTML to check all pairs.
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const graphFor=vm.runInNewContext(fs.readFileSync(__dirname+'/cluster_graph.js','utf8')+'\nclusterGraph');
const contours=vm.runInNewContext(fs.readFileSync(__dirname+'/tag_contours.js','utf8')+'\ntagContours',{Math,Number});
// Two separated islands of one cluster, an outlier, and a second cluster between them.
const fixture=[[-3100,0],[-3000,60],[-3000,-60],[3100,0],[3000,60],[3000,-60],
               [10000,10000],[0,0],[50,-60],[-50,50]].map(p=>Object.freeze(p));
const islands=contours(fixture,[{members:[0,1,2,3,4,5,6]},{members:[7,8,9]}]);
assert.equal(islands.length,3);
assert.equal(islands.filter(r=>r.group===0).length,2);
assert.ok(islands.every(r=>r.count===3&&r.x1-r.x0<1000));
assert.equal(contours(fixture,[{members:[0,1]}]).length,0);
const catalog={labels:[0,0,1,2,-1],groups:[[0,1],[2],[3]].map((members,k)=>({label:'G'+k,members}))};
const graph=graphFor(catalog,[
  [0,0,[[1,10],[2,7]]],[0,0,[[0,10],[2,13]]],[0,0,[[0,7]]],[0,0,[]],null
]);
assert.equal(graph.edges.length,1);
assert.equal(graph.nodes[0].inside.length,1);
assert.equal(graph.edges[0].count,2);
assert.equal(graph.edges[0].examples[0][2],13);
assert.equal(graph.nodes[2].adjacent.length,0);
assert.equal(graph.members(graph.nodes[2]).length,1);
assert.ok(graph.positions().every(p=>Number.isFinite(p.x+p.y+p.r)));
if(process.argv[2]){
  const page=fs.readFileSync(process.argv[2],'utf8');
  const {clusters,tags}=JSON.parse(page.split('metrics}=')[1].split(';\nconst $=')[0]);
  const rows=JSON.parse(page.split('const rows=')[1].split(';\nconst atlas=')[0]);
  const layer=JSON.parse(page.split('const graphMap=')[1].split(';\nif(graphMap)')[0]);
  const original=rows.map(row=>row?.slice(0,2));
  if(layer){
    assert.deepEqual(Object.keys(layer.levels),['g96','g192','g320']);
    assert.equal(layer.xy.length,rows.length);
    rows.forEach((r,i)=>{
      assert.ok(layer.xy[i].every(x=>Number.isInteger(x)&&Math.abs(x)<=10000));
      assert.equal(layer.scores[i].length,r?.[2].length??0);
      assert.ok(layer.scores[i].every(w=>Number.isFinite(w)&&w>0));
    });
    Object.assign(clusters,layer.levels);
  }
  const pairs=new Set();
  rows.forEach((r,i)=>r?.[2].forEach(([j])=>pairs.add([Math.min(i,j),Math.max(i,j)].join(','))));
  for(const [size,c] of Object.entries(clusters)){
    if(layer?.projections){
      const {xy,centers,nearby}=layer.projections[size];
      assert.equal(centers.length,c.groups.length);
      assert.equal(nearby.length,c.groups.length);
      assert.equal(xy.length,rows.length);
      assert.ok(xy.every(pair=>pair.length===2&&pair.every(x=>Number.isInteger(x)&&Math.abs(x)<=10000)));
      for(const [i,edges] of nearby.entries()){
        assert.equal(edges.length,5);
        assert.equal(new Set(edges.map(([id])=>id)).size,5);
        edges.forEach(([j,score],k)=>{
          assert.ok(j!==i&&c.groups[j]&&Math.abs(score)<=1);
          if(k>0)assert.ok(score<=edges[k-1][1]);
        });
      }
      assert.ok(contours(xy,c.groups).length>0);
    }
    const ids=c.groups.flatMap((g,j)=>{
      assert.ok(g.members.every(i=>rows[i]&&c.labels[i]===j));
      return g.members;
    });
    assert.equal(ids.length,new Set(ids).size);
    assert.equal(ids.length,rows.filter(Boolean).length);
    const shapes=contours(size.startsWith('g')?layer.xy:rows,c.groups);
    if(layer)assert.ok(contours(size.startsWith('g')?rows:layer.xy,c.groups).length>0);
    assert.deepEqual(rows.map(row=>row?.slice(0,2)),original);
    assert.ok(shapes.length>0);
    for(const shape of shapes){
      assert.equal(c.labels[shape.tag],shape.group);
      assert.ok(shape.count>=3&&shape.loop.every(([x,y])=>Number.isFinite(x+y)));
    }
    console.log(size,'clusters,',shapes.length,'contours,',new Set(shapes.map(r=>r.group)).size,'clusters with contours');
    const g=graphFor(c,rows);
    const observed=new Map();
    let inside=0;
    for(const pair of pairs){
      const [a,b]=pair.split(',').map(i=>c.labels[i]).sort((a,b)=>a-b);
      if(a===b){inside++;continue}
      const key=a+','+b;
      observed.set(key,(observed.get(key)||0)+1);
    }
    assert.equal(c.groups.length,g.nodes.length);
    if(!size.startsWith('g'))assert.equal(Number(size),g.nodes.length);
    assert.equal(observed.size,g.edges.length);
    assert.equal(inside,g.nodes.reduce((n,t)=>n+t.inside.length,0));
    assert.ok(g.positions().every(p=>Number.isFinite(p.x+p.y+p.r)));
    for(const e of g.edges){
      assert.equal(e.count,observed.get(e.a+','+e.b));
      for(const [i,j] of e.examples){
        assert.equal(c.labels[i],e.a);
        assert.equal(c.labels[j],e.b);
      }
    }
    const a=c.labels[tags.indexOf('여행')];
    console.log(size,'groups,',g.edges.length,'bridges,',g.backbone.size,'overview edges, top travel counts',g.nodes[a].adjacent.slice(0,3).map(e=>e.count).join(','));
  }
}
console.log('Cluster graph OK');
