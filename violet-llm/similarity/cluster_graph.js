// The graph is the union of the directed top-six lists. A reciprocal pair
// contributes one edge. Pair counts are not sums of co-occurring works.
function clusterGraph(catalog, rows) {
  const {labels, groups} = catalog;
  const nodes = groups.map(({members, label, topic}, id) => ({
    id, members, label:topic?.name||label, topic,
    name:topic?.short_name||label.split(' · ')[0], tag:members[0],
    adjacent:[], inside:[], points:null
  }));
  const seen = new Set(), pairs = new Map(), n = nodes.length;
  rows.forEach((row, i) => {
    if (!row) return;
    for (const [j, count] of row[2]) {
      const k = Math.min(i,j)*rows.length + Math.max(i,j);
      if (seen.has(k)) continue;
      seen.add(k);
      const a = Math.min(labels[i], labels[j]), b = Math.max(labels[i], labels[j]);
      if (a === b) {
        nodes[a].inside.push([i,j]);
        continue;
      }
      const key = a*n+b;
      if (!pairs.has(key)) {
        const edge = {a,b, count:0, examples:[], other:id=>id===a?b:a};
        pairs.set(key,edge);
        nodes[a].adjacent.push(edge);
        nodes[b].adjacent.push(edge);
      }
      const edge = pairs.get(key);
      edge.count++;
      // Keep a few interpretable examples; the weight counts every distinct pair.
      if (edge.examples.length < 3 || count > edge.examples[2][2]) {
        edge.examples.push(labels[i]===a ? [i,j,count] : [j,i,count]);
        edge.examples.sort((p,q)=>q[2]-p[2]);
        edge.examples.length = Math.min(3,edge.examples.length);
      }
    }
  });
  const byCount = (u,v) => v.count-u.count || u.a-v.a || u.b-v.b;
  for (const g of nodes) g.adjacent.sort(byCount);
  const edges = Array.from(pairs.values()).sort(byCount);
  const backbone = new Set(nodes.flatMap(g=>g.adjacent.slice(0,2)));
  // Avoid giving groups that often appear together nearly identical hues.
  const conflicts = nodes.map(()=>new Set());
  for (const g of nodes) {
    const nearby = [g.id,...g.adjacent.slice(0,6).map(edge=>edge.other(g.id))];
    for (const i of nearby) for (const j of nearby) if (i!==j) conflicts[i].add(j);
  }
  const hues = [];
  for (const g of [...nodes].sort((a,b)=>conflicts[b.id].size-conflicts[a.id].size)) {
    const used = [...conflicts[g.id]].map(i=>hues[i]).filter(x=>x!==undefined);
    let best = -1;
    for (let k=0;k<72;k++) {
      const h = (g.id*137.508 + 171 + k*5)%360;
      let gap=360;
      for (const u of used) gap=Math.min(gap,Math.abs(h-u),360-Math.abs(h-u));
      if (gap>best) {best=gap;hues[g.id]=h}
    }
  }
  let overview;
  // Arrange at two scales. A weak centering force and repulsion separate
  // unrelated points. Only real, observed pairs provide attraction.
  function layout(ids, links, global) {
    const count = ids.length, step = 1 / Math.sqrt(count);
    const items = ids.map((id,k) => {
      const theta = k*2.39996323, d = Math.sqrt((k+.5)/count);
      const r = global ? .25 + .49*Math.sqrt(nodes[id].members.length/(rows.length/n)) : .58;
      return {id,x:d*Math.cos(theta),y:d*Math.sin(theta),dx:0,dy:0,r:r*step};
    });
    const lookup = new Map(items.map(p=>[p.id,p]));
    const springs = links.map(([a,b,w])=>[lookup.get(a),lookup.get(b),w]);
    const iterations = global ? 165 : 68;
    for (let t=0;t<iterations;t++) {
      const cooling = (1-t/iterations);
      for (const p of items) {
        p.dx = -p.x*.032; p.dy = -p.y*.032;
      }
      for (const [a,b,w] of springs) {
        const x=b.x-a.x, y=b.y-a.y;
        const force=Math.min(.10, .018*w);
        a.dx+=x*force; a.dy+=y*force;
        b.dx-=x*force; b.dy-=y*force;
      }
      for (let a=0;a<count;a++) {
        const p=items[a];
        for (let b=0;b<a;b++) {
          const q=items[b],x=q.x-p.x,y=q.y-p.y;
          const d2=x*x+y*y+1e-9,d=Math.sqrt(d2);
          const push=Math.max(0,(p.r+q.r)/d-1)*.39+.037*step*step/d2;
          p.dx-=x*push; p.dy-=y*push;
          q.dx+=x*push; q.dy+=y*push;
        }
      }
      for (const p of items) {
        const f=Math.min(cooling**.5,step*cooling/Math.max(1e-8,Math.hypot(p.dx,p.dy)));
        p.x+=p.dx*f; p.y+=p.dy*f;
      }
    }
    const bound=Math.max(.001,...items.map(p=>Math.hypot(p.x,p.y)+p.r));
    for (const p of items) {
      p.x/=bound;p.y/=bound;p.r/=bound;
      if (!global) {
        const spread=Math.max(.025,Math.hypot(p.x,p.y))**(-.28);
        p.x*=spread;p.y*=spread;
      }
    }
    return items;
  }
  function members(g) {
    if (!g.points) g.points=layout(g.members,g.inside.map(([a,b])=>[a,b,3]),false);
    return g.points;
  }
  function positions() {
    if (!overview) overview=layout(nodes.map(g=>g.id),
      [...backbone].map(e=>[e.a,e.b,Math.log1p(e.count)]),true);
    return overview;
  }
  return {nodes,edges,backbone,members,positions,hues};
}

if (typeof module !== 'undefined') module.exports = clusterGraph;
