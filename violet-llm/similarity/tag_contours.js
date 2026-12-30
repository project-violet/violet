// Smoothed density contours in the same world coordinates as the t-SNE points.
// One cluster may have several islands. A lone outlier cannot produce a contour.
function tagContours(rows, groups) {
  const N=512, step=45, offset=N/2, sigma=4.6, reach=15;
  const total=new Float32Array(N*N), local=new Float32Array(N*N);
  const mask=new Uint8Array(N*N), touched=[], weights=new Float32Array(2*reach+1);
  const kernel=d=>Math.exp(-.5*d*d/(sigma*sigma));
  function accumulate(id,field) {
    const x=rows[id][0]/step+offset, y=rows[id][1]/step+offset;
    const x0=Math.round(x)-reach, y0=Math.round(y)-reach;
    for(let k=0;k<weights.length;k++)weights[k]=kernel(x0+k-x);
    for(let j=0;j<weights.length;j++){
      const scale=kernel(y0+j-y),start=(j+y0)*N+x0;
      for(let k=0;k<weights.length;k++){
        const p=start+k;
        if(field===local&&!field[p])touched.push(p);
        field[p]+=scale*weights[k];
      }
    }
  }
  for(const g of groups)for(const i of g.members)accumulate(i,total);
  // Competing clusters reduce the area around mixed points without changing
  // their membership. The threshold and bandwidth are display settings only.
  const level=p=>local[p]-1.55-.78*(total[p]-local[p]);
  const world=q=>(q-offset)*step;
  const rings=[];
  for(let group=0;group<groups.length;group++){
    const members=groups[group].members;
    for(const i of members)accumulate(i,local);
    const cells=[];
    for(const p of touched)if(level(p)>0){
      for(const a of [p,p-1,p-N,p-N-1])if(!mask[a]){mask[a]=1;cells.push(a)}
    }
    // Marching squares. Use the grid-edge ID as an exact join key, with
    // linear interpolation for the display position. Keep diagonal peaks apart.
    const segments=new Map();
    for(const k of cells){
      mask[k]=0;
      const v=[k,k+1,k+N+1,k+N], val=v.map(level);
      const edge=[2*k,2*(k+1)+1,2*(k+N),2*k+1];
      for(let a=0;a<4;a++){
        const b=(a+1)%4;
        if(val[a]>0||val[b]<=0)continue;
        let c=b;
        while(val[(c+1)%4]>0)c=(c+1)%4;
        const f=val[a]/(val[a]-val[b]);
        const x=v[a]%N+(v[b]%N-v[a]%N)*f;
        const y=Math.floor(v[a]/N)+(Math.floor(v[b]/N)-Math.floor(v[a]/N))*f;
        segments.set(edge[a],{next:edge[c],x:world(x),y:world(y)});
      }
    }
    for(const p of touched)local[p]=0;
    touched.length=0;
    while(segments.size){
      const first=segments.keys().next().value, loop=[];
      let id=first,x0=Infinity,x1=-Infinity,y0=Infinity,y1=-Infinity;
      do{
        const {x,y,next}=segments.get(id);
        segments.delete(id);id=next;loop.push([x,y]);
        x0=Math.min(x0,x);x1=Math.max(x1,x);y0=Math.min(y0,y);y1=Math.max(y1,y);
      }while(id!==first);
      if(loop.length<9)continue;
      // Anchor each label to a tag that is inside this island.
      const inside=members.filter(i=>{
        const [x,y]=rows[i];
        if(x<x0||x>x1||y<y0||y>y1)return false;
        let hit=false;
        for(let a=0,b=loop.length-1;a<loop.length;b=a++){
          const [u,v]=loop[a],[s,t]=loop[b];
          if((v>y)!==(t>y)&&x<(s-u)*(y-v)/(t-v)+u)hit=!hit;
        }
        return hit;
      });
      if(inside.length<3)continue;
      rings.push({group,loop,x0,x1,y0,y1,tag:inside[0],count:inside.length});
    }
  }
  return rings.sort((a,b)=>b.count-a.count);
}

if (typeof module !== 'undefined') module.exports = tagContours;
