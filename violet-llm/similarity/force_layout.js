// Offline preprocessing only. Pass just coordinates and weighted integer pairs.
const {UndirectedGraph} = require('graphology');
const forceAtlas2 = require('graphology-layout-forceatlas2');

function place({xy, edges, weights, iterations, settings}) {
  if (xy.length < 2 || !edges.length) return xy;
  const graph = new UndirectedGraph();
  xy.forEach(([x,y],i)=>graph.addNode(i,{x,y}));
  edges.forEach(([i,j],k)=>graph.addEdge(i,j,{weight:weights[k]}));
  const layout = forceAtlas2(graph,{iterations, settings});
  return xy.map((_,i)=>[layout[i].x,layout[i].y]);
}

const input = JSON.parse(require('fs').readFileSync(0,'utf8'));
process.stdout.write(JSON.stringify(Array.isArray(input)?input.map(place):place(input)));
