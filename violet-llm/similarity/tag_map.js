// Optional layer in the offline work explorer. No fetches or remote assets.
(() => {
'use strict';
const rows=__MAP_DATA__;
const atlas=el('section');
const graphMap=__GRAPH_DATA__;
if(graphMap)Object.assign(clusters,graphMap.levels);
const leiden=()=>state.size.startsWith('g');
const sizeKey=()=>state.size.replace(/^g/,'');
let xy=rows;
let projection=null,showNearby=true,preview=-1;
const comparing=()=>mode==='cloud'&&projection!==null;
const nearby=()=>projection?.nearby[catalog.labels[active]]||[];
atlas.id='atlas';
atlas.hidden=true;
atlas.setAttribute('aria-label','태그 지도');
atlas.innerHTML=`
<div id="map-compare" ${graphMap?'':'hidden'}>
 <div class="compare-switch" id="map-layout" role="group" aria-label="점 배치">
  <span>점 배치</span><button id="map-tsne">t-SNE</button><button id="map-fa2">ForceAtlas2</button>
  <button id="map-similarity" ${graphMap?.projections?'':'hidden'} title="군집 중심은 SVD 유사도로, 군집 안의 태그는 ForceAtlas2로 배치">군집 유사도</button>
 </div>
 <div class="compare-switch" role="group" aria-label="군집 방식">
  <span>군집</span><button id="map-kmeans">K-평균</button><button id="map-leiden">Leiden</button>
 </div>
 <span id="map-match"></span>
</div>
<div id="map-stage">
 <canvas id="map-view" tabindex="0" aria-label="태그 지도. 방향키로 이동, 더하기와 빼기로 확대·축소, 0으로 전체 보기. 태그 검색과 옆 목록으로도 선택할 수 있습니다."></canvas>
 <div class="map-tools" id="map-modes"><button id="map-cloud">태그 분포</button><button id="map-groups">군집 연결</button><button id="map-all">전체 군집</button><button id="map-net">연관망</button></div>
 <div class="map-tools" id="map-size" role="group" aria-label="지도 군집 수"><span>군집</span></div>
 <div id="map-tip" hidden></div>
 <div id="map-caption"></div>
 <div class="map-tools" id="map-layers" role="group" aria-label="분포 표시">
  <button id="map-outline" aria-pressed="true">군집 윤곽</button>
  <button id="map-names" aria-pressed="true">이름</button>
  <button id="map-lines" aria-pressed="true">연결선</button>
 </div>
 <div class="map-tools" id="map-zoom">
  <button id="map-minus" class="symbol" aria-label="축소">−</button>
  <span id="map-scale"></span>
  <button id="map-plus" class="symbol" aria-label="확대">+</button>
  <button id="map-reset">전체 보기</button>
 </div>
</div>
<aside id="map-info">
 <div class="eyebrow"><span><i id="map-dot"></i><strong id="map-id"></strong></span><span id="map-n"></span></div>
 <div aria-live="polite"><h2 id="map-title"></h2><p id="map-meta"></p></div>
 <div id="group-topic" hidden><strong id="topic-title"></strong><p id="topic-desc"></p></div>
 <div class="actions"><button id="map-focus">선택 확대</button><button id="map-results">작품 보기 ↓</button></div>
 <div id="neighbor-switch" role="group" aria-label="이웃 비교" hidden>
  <button id="near-groups">유사 군집</button><button id="near-tags">연관 태그</button>
 </div>
 <div class="minor"><span id="link-title"></span><small id="link-unit"></small></div>
 <div id="map-links"></div>
 <div id="map-more">
  <div class="minor">같은 군집의 다른 태그</div>
  <div class="chips" id="map-peers"></div>
 </div>
 <button class="list" id="map-members">군집 전체 태그 보기 ↓</button>
</aside>
<div id="map-legend">
 <span class="colors"><i></i>색 · 군집</span>
 <span class="radius"><i></i><i></i><span id="map-key-size"></span></span>
 <span class="stroke"><i></i><span id="map-key-line"></span></span>
 <span class="help" id="map-help"></span>
</div>`;
$('focus').before(atlas);
const searchBox=$('form').parentElement;
searchBox.id='map-search';
const titleNode=document.querySelector('header h1'), originalTitle=titleNode.textContent;
const view=$('map-view'),ctx=view.getContext('2d'),tip=$('map-tip');
const clamp=(v,a,b)=>Math.max(a,Math.min(b,v));
const TAU=2*Math.PI, maxZoom=80;
const all=rows.map((p,i)=>p?i:-1).filter(i=>i>=0).sort((a,b)=>df[a]-df[b]);
let palette=[];
const dotColor=id=>palette[catalog.labels[id]]||'#b4b0c5';
const badge=id=>{const b=el('i');b.style.setProperty('--dot',dotColor(id));return b};
const sizeButtons=['96','192','320'].map(key=>{
 const b=button(key,()=>{if(key!==sizeKey())change({size:(leiden()?'g':'')+key})});
 $('map-size').append(b);return [key,b];
});
$('map-kmeans').onclick=()=>{if(leiden())change({size:sizeKey()})};
$('map-leiden').onclick=()=>{if(!leiden())change({size:'g'+sizeKey()})};
for(const layout of ['tsne','fa2','similarity'])$('map-'+layout).onclick=()=>{
 if((state.layout||'tsne')!==layout){
   if(layout==='similarity')showNearby=true;
   change({layout});
 }
};
for(const [id,on] of [['near-groups',true],['near-tags',false]])$(id).onclick=()=>{
 showNearby=on;updatePanel();drawSoon();
};
let W=0,H=0,ratio=1,scale=1,zoom=1,cx=0,cy=0,hover=-1;
const modesById={groups:'map-groups',all:'map-all',cloud:'map-cloud',network:'map-net'};
const initialMode=new URLSearchParams(location.hash.slice(1)).get('view');
let mode=Object.hasOwn(modesById,initialMode)?initialMode:'cloud';
const regionCache=new Map();
let rings=[],anchors=[],pickingRegion=null,heldPoint=false;
const enabled=id=>$(id).getAttribute('aria-pressed')==='true';
let graph,edgesOnScreen=[],areas=[],edgeHover=null;
const grouped=()=>mode==='groups'||mode==='all';
const fixed=()=>mode==='groups'||mode==='network';
let catalog,active=-1,frame=0,targets=[],captions=[],direct=[],center=[0,0];
const radius=df.map(n=>.67+Math.log10(1+n)*.385);
const screen=([x,y])=>[(x-cx)*scale+center[0],(y-cy)*scale+center[1]];
const point=i=>screen(xy[i]);
const drawSoon=()=>{if(!frame)frame=requestAnimationFrame(draw)};
function reset(){zoom=1;cx=cy=0;clearHover();drawSoon()}
function clearHover(){hover=-1;edgeHover=null;pickingRegion=null;tip.hidden=true;view.style.cursor=fixed()?'default':'grab'}
function focusTag(i,level){
 if(!rows[i])return;
 zoom=level;[cx,cy]=xy[i];clearHover();drawSoon();
}
function zoomAt(f,x=center[0],y=center[1]){
 if(fixed())return;
 const z=clamp(zoom*f,1,maxZoom);
 if(z===zoom)return;
 if(z===1){reset();return}
 cx+=(x-center[0])/scale*(1-zoom/z);
 cy+=(y-center[1])/scale*(1-zoom/z);
 zoom=z;clearHover();drawSoon();
}
function choose(i){
 if(mode==='all')setMode('groups');
 if(i===active){if(mode==='cloud')focusTag(i,Math.max(zoom,8));return}
 goTag(i);
}
function setMode(next){
 if(mode!==next)reset();
 mode=next;
 for(const [key,id] of Object.entries(modesById))$(id).setAttribute('aria-pressed',String(key===mode));
 $('map-modes').dataset.view=mode;
 $('map-zoom').hidden=fixed();
 $('map-layers').hidden=mode!=='cloud';
 $('map-layout').hidden=mode!=='cloud';
 $('map-caption').hidden=mode==='cloud';
 if(mode==='cloud'){
   rings=regionsFor(catalog);
   anchors=[];
   for(const r of rings)anchors[r.group]??=r.tag;
 }
 $('map-key-size').textContent=mode==='all'?'원 크기 · 태그 수':'점 크기 · 등장 편수';
 $('map-key-line').textContent=grouped()?'선 굵기 · 연결된 태그 쌍 수':mode==='cloud'?'실선 · 연관 태그　점선 · 군집 간 연결':'선 · NPMI + SVD';
 $('map-caption').textContent={
   groups:'NPMI + SVD  ·  연결이 많은 군집 최대 6개',
   all:catalog.groups.length+'개 군집  ·  군집별 상위 2개 + 강조 군집 상위 6개',
   cloud:fmt(all.length)+'개 태그', network:'NPMI + SVD  ·  연결 두 단계'
 }[mode];
 $('map-help').textContent={
   groups:'원 안은 같은 군집이에요. 선의 숫자를 가리키면 연결된 태그 쌍을 볼 수 있어요.',
   all:'각 원은 군집 하나예요. 원을 눌러 그 군집의 태그와 연결을 펼쳐 보세요.',
   cloud:'드래그로 이동 · 휠로 확대 · 10배부터 작품 수 표시',
   network:'중심에서 한 단계, 두 단계 떨어진 연관 태그예요. 점을 누르면 중심이 바뀌어요.'
 }[mode];
 updatePanel();
 clearHover();drawSoon();
}
function updatePanel(){
 const t=active,n=catalog.labels[t],g=catalog.groups[n];
 const groupsFirst=comparing()&&showNearby;
 preview=-1;
 $('neighbor-switch').hidden=!comparing();
 $('near-groups').setAttribute('aria-pressed',String(showNearby));
 $('near-tags').setAttribute('aria-pressed',String(!showNearby));
 direct=rows[t]?.[2]||[];
 $('map-dot').style.setProperty('--dot',dotColor(t));
 $('map-title').textContent=tags[t];
 $('map-meta').textContent=fmt(df[t])+'편에서 등장'+(df[t]&&df[t]<10?' · 임시 배정':'');
 const hasTopics=catalog.named!==undefined;
 $('group-topic').hidden=!g||!hasTopics;
 if(g&&hasTopics){
   $('topic-title').textContent=g.topic?.name||'군집 이름 보류';
   $('topic-desc').textContent=g.topic?.description||'대표어 · '+g.label;
 }else if((grouped()||mode==='cloud')&&g){
   $('map-meta').append(el('br'),document.createTextNode(g.label));
 }
 $('map-names').textContent=hasTopics?'군집명·태그':'이름';
 if(hasTopics&&mode==='cloud')$('map-help').textContent='이름 있는 군집 '+catalog.named+'개 · 2배부터 태그, 10배부터 작품 수 표시';
 if(comparing()){
   $('map-help').textContent='군집 간 거리는 근사치예요. 군집을 바꾸면 점도 다시 배치돼요.';
   $('map-key-line').textContent=groupsFirst?'점선 · 유사 군집 상위 5개　실선 · 확대 시 연관 태그':'실선 · 연관 태그';
 }
 $('map-focus').textContent=grouped()?'태그 연관망':'선택 확대';
 $('map-id').textContent=g?'군집 '+String(n+1).padStart(3,'0'):'미배정';
 $('map-n').textContent=g?fmt(g.members.length)+'개 태그':'';
 $('map-results').disabled=!g;$('map-focus').disabled=!g;$('map-members').disabled=!g;
 $('map-links').replaceChildren();
 $('link-title').textContent=groupsFirst?'가까운 주제':grouped()?'연결된 군집':'연관 태그';
 $('link-unit').textContent=groupsFirst?'SVD 코사인 유사도':grouped()?'연결 태그 쌍':'함께 나온 작품';
 const links=groupsFirst?nearby():grouped()?(graph.nodes[n]?.adjacent.slice(0,6)||[]):direct;
 links.forEach((item,rank)=>{
   const [i,count]=groupsFirst?[graph.nodes[item[0]].tag,item[1]]:
     grouped()?[graph.nodes[item.other(n)].tag,item.count]:item;
   const b=button('',()=>choose(i));
   const other=graph.nodes[catalog.labels[i]];
   const held=groupsFirst&&hasTopics&&!other.topic;
   const label=held?'군집 '+String(other.id+1).padStart(3,'0')+' · 이름 보류':
     grouped()||groupsFirst?other.label.split(' · ').slice(0,2).join(' · '):tags[i];
   if(groupsFirst){
     const num=el('span',rank+1,'near-rank');
     num.style.background=dotColor(i);
     b.append(num,el('b',label),el('small',count.toFixed(3)));
     b.title=other.topic?.description||other.label;
     b.onmouseenter=b.onfocus=()=>{preview=other.id;drawSoon()};
     b.onmouseleave=b.onblur=()=>{preview=-1;drawSoon()};
   }else b.append(badge(i),el('b',label),el('small',fmt(count)+(grouped()?'쌍':'편')));
   if(grouped())b.title=examples(item);
   $('map-links').append(b);
 });
 if(!links.length)$('map-links').append(el('p',g?'표시할 연결이 없어요.':'이 태그가 나온 작품이 없어 지도에 표시되지 않아요.'));
 const visible=new Set(grouped()?[t]:[t,...direct.map(([i])=>i)]);
 const peers=g?g.members.filter(i=>!visible.has(i)).slice(0,10):[];
 $('map-more').hidden=!peers.length;
 $('map-peers').replaceChildren(...peers.map(i=>button(tags[i],()=>choose(i),'chip')));
 for(const [key,b] of sizeButtons){
   const c=clusters[(leiden()?'g':'')+key];
   b.textContent=c.groups.length;
   b.setAttribute('aria-label',c.groups.length+'개 군집으로 보기');
   b.setAttribute('aria-pressed',String(key===sizeKey()));
 }
 const fa=state.layout==='fa2';
 for(const [id,on] of [['tsne',!fa&&!projection],['fa2',fa],['similarity',!!projection],['kmeans',!leiden()],['leiden',leiden()]]){
   $('map-'+id).setAttribute('aria-pressed',String(on));
 }
 const same=direct.filter(([j])=>catalog.labels[j]===n).length;
 $('map-match').textContent=direct.length?tags[t]+' 연관 태그 '+direct.length+'개 중 '+same+'개가 같은 군집':'연관 태그 없음';
}
function regionsFor(c){
 const cacheKey=state.size+'-'+(state.layout||'tsne');
 if(!regionCache.has(cacheKey)){
   const shapes=tagContours(xy,c.groups);
   for(const r of shapes){
     const path=new Path2D(),points=r.loop;
     const [u,v]=points[0],[s,t]=points[points.length-1];
     path.moveTo((u+s)/2,(v+t)/2);
     for(let j=0;j<points.length;j++){
       const [x,y]=points[j],[a,b]=points[(j+1)%points.length];
       path.quadraticCurveTo(x,y,(x+a)/2,(y+b)/2);
     }
     path.closePath();r.path=path;
   }
   if(regionCache.size>=4)regionCache.delete(regionCache.keys().next().value);
   regionCache.set(cacheKey,shapes);
 }
 return regionCache.get(cacheKey);
}
refreshMap=()=>{
 const visible=state.mode==='tag';
 const opening=atlas.hidden;
 atlas.hidden=!visible;
 document.body.classList.toggle('with-map',visible);
 titleNode.textContent=visible?'태그 지도':originalTitle;
 if(!visible)return;
 $('hint').classList.add('quiet');
 projection=state.layout==='similarity'?graphMap.projections[state.size]:null;
 const coords=projection?.xy||(state.layout==='fa2'?graphMap.xy:rows);
 if(xy!==coords){
   xy=coords;
   if(mode==='cloud'&&zoom>1&&rows[state.tag])focusTag(state.tag,zoom);
   else reset();
 }
 if(catalog!==clusters[state.size]){
   catalog=clusters[state.size];graph=clusterGraph(catalog,rows);
   palette=graph.hues.map((h,i)=>'hsl('+h.toFixed(1)+' 86% '+[68,73,63][i%3]+'%)');
   if(mode!=='cloud')reset();
 }
 const previous=active;
 active=state.tag;
 if(opening||previous<0)reset();
 else if(previous!==active&&rows[active]){
   if(zoom>1&&mode==='cloud'&&!heldPoint)focusTag(active,zoom);
   else if(mode==='all')reset();
   else clearHover();
 }
 setMode(mode);
};
$('query').addEventListener('input',()=>$('hint').classList.remove('quiet'));
$('form').addEventListener('submit',()=>{if(!$('suggest').children.length)$('hint').classList.remove('quiet')},true);
for(const [key,id] of Object.entries(modesById))$(id).onclick=()=>setMode(key);
for(const id of ['map-outline','map-names','map-lines'])$(id).onclick=()=>{
 $(id).setAttribute('aria-pressed',String(!enabled(id)));
 clearHover();drawSoon();
};
$('map-focus').onclick=()=>{
 if(grouped()){setMode('network');return}
 setMode('cloud');focusTag(active,Math.max(zoom,12));
};
$('map-results').onclick=()=>$('head').scrollIntoView({block:'start'});
$('map-members').onclick=()=>$('focus').scrollIntoView({block:'start'});
$('map-plus').onclick=()=>zoomAt(1.65);
$('map-minus').onclick=()=>zoomAt(1/1.65);
$('map-reset').onclick=reset;

function circle(x,y,r,fill,stroke,width=1){
 ctx.beginPath();ctx.arc(x,y,r,0,TAU);
 if(fill){ctx.fillStyle=fill;ctx.fill()}
 if(stroke){ctx.lineWidth=width;ctx.strokeStyle=stroke;ctx.stroke()}
}
function line(a,b,color,width){
 ctx.strokeStyle=color;ctx.lineWidth=width;ctx.beginPath();ctx.moveTo(...a);ctx.lineTo(...b);ctx.stroke();
}
function box(x,y,w,h,r,fill){
 ctx.fillStyle=fill;ctx.beginPath();ctx.roundRect(x,y,w,h,r);ctx.fill();
}
function caption(i,x,y,priority=false,selected=false,offset=12,neighbor=false){
 const group=mode==='cloud'&&zoom<2?catalog.groups[catalog.labels[i]]:null;
 const text=group?.topic?.short_name||tags[i]+(mode==='cloud'&&zoom>=10?' · '+fmt(df[i])+'편':'');
 const font=selected?14:priority?13:12;
 ctx.font=(selected?'bold ':'600 ')+font+'px system-ui, sans-serif';
 const w=Math.min(W-18,ctx.measureText(text).width+14),h=font+9;
 let left=clamp(x-w/2,5,W-w-5);
 let top=y<56+offset+h?y+offset:y-offset-h;
 if(selected&&comparing()&&showNearby&&zoom<5){
   // Keep the selected label off the numbered similarity markers.
   const choices=[[left,top],[left,y+offset],[x-offset-w,y-h/2],[x+offset,y-h/2],
                  [left,y+offset+h+6],[left,y-offset-2*h-6]];
   const spot=choices.find(([l,t])=>l>=5&&l+w<=W-5&&t>=55&&t+h<H-(W<580?95:53)&&
     !captions.some(([a,b,c,d])=>l<a+c+2&&l+w>a-2&&t<b+d+2&&t+h>b-2));
   if(!spot)return;
   [left,top]=spot;
 }
 if(top<0||top+h>H)return;
 if(!selected){
   const [u,v]=mode==='network'?center:rows[active]?point(active):[-100,-100];
   const free=(l,t)=>l>=5&&l+w<=W-5&&t>=0&&t+h<=H&&
     (mode!=='cloud'||(t>55&&t+h<H-(W<580?95:54)))&&
     !(l<=u+16&&l+w>=u-16&&t<=v+16&&t+h>=v-16)&&
     !captions.some(([a,b,c,d])=>l<=a+c+6&&l+w+6>=a&&t<=b+d+4&&t+h+4>=b);
   if(neighbor){
     // Close neighbors often fall under the selected label. Try both sides,
     // with a short leader to the original dot. Never move a tag to fit text.
     const sides=x<u?[-1,1]:[1,-1];
     const spots=[0,1,-1,2,-2].flatMap(k=>sides.map(s=>[
       x+(s>0?23:-23-w),y-h/2+k*(h+7)]));
     const spot=spots.find(([l,t])=>free(l,t));
     if(spot){
       [left,top]=spot;
       line([x,y],[clamp(x,left,left+w),top+h/2],dotColor(i),1.3);
     }else if(!free(left,top))return;
   }else if(!free(left,top))return;
 }
 captions.push([left,top,w,h,i]);
 box(left,top,w,h,6,selected?'#ffffff':priority?'#151831f9':'#101328c9');
 if(neighbor){
   ctx.strokeStyle=dotColor(i);ctx.lineWidth=1.2;ctx.stroke();
 }
 ctx.fillStyle=selected?'#222140':priority?'#ffffff':'#e6e7f9';
 ctx.fillText(text,left+w/2,top+h/2,w-10);
}
function drawRegions(highlight){
 const selected=catalog.labels[active];
 const visible=(r)=>r.x1>=cx-center[0]/scale&&r.x0<=cx+center[0]/scale&&
                     r.y1>=cy-center[1]/scale&&r.y0<=cy+center[1]/scale;
 ctx.save();
 ctx.translate(center[0]-cx*scale,center[1]-cy*scale);
 ctx.scale(scale,scale);
 for(const r of rings){
   if(!visible(r))continue;
   const hot=r.group===highlight, chosen=r.group===selected;
   const color=palette[r.group];
   const muted=(hover>=0||preview>=0)&&!hot&&!chosen;
   const [x,y]=xy[r.tag];
   const shade=ctx.createRadialGradient(x,y,0,x,y,Math.max(r.x1-r.x0,r.y1-r.y0)*.76);
   shade.addColorStop(0,color);
   shade.addColorStop(1,color.replace('%)','% / .14)'));
   ctx.fillStyle=shade;
   ctx.globalAlpha=(hot ? .48:chosen ? .36:muted ? .075:.28)*clamp(2/Math.sqrt(zoom),.42,1);
   ctx.fill(r.path);
   const width=hot?2.1:chosen?1.7:1;
   ctx.strokeStyle=color;
   ctx.lineWidth=width/scale;
   ctx.globalAlpha=hot||chosen ? .92:muted ? .14:.47;
   ctx.stroke(r.path);
 }
 ctx.restore();
}
function regionLabels(){
 const used=[],marked=new Set(),hasTopics=catalog.named!==undefined;
 const gap=clamp(Math.min(W,H)*.135,66,104);
 for(const r of rings){
   const i=r.tag;
   const topic=catalog.groups[r.group].topic;
   if((hasTopics&&!topic)||marked.has(r.group)||r.count<6)continue;
   if(r.group===catalog.labels[active]&&zoom<2)continue;
   const x=((r.x0+r.x1)/2-cx)*scale+center[0],y=(r.y0-cy)*scale+center[1];
   if(x<24||x>W-24||y<86||y>H-(W<580?97:54))continue;
   if(used.some(([a,b])=>Math.hypot(x-a,y-b)<gap))continue;
   const text=topic?.short_name||tags[i];
   ctx.font=topic?'bold 15px system-ui, sans-serif':'bold 13px system-ui, sans-serif';
   const w=ctx.measureText(text).width+25,h=topic?25:21;
   const left=clamp(x-w/2,5,W-w-5),top=y-h-3;
   if(captions.some(([a,b,c,d])=>left<a+c+7&&left+w+7>a&&top<b+d+6&&top+h+6>b))continue;
   captions.push([left,top,w,h,i]);used.push([x,y]);marked.add(r.group);
   box(left,top,w,h,6,'#0e1129e0');
   if(topic){ctx.strokeStyle=palette[r.group];ctx.lineWidth=.8;ctx.stroke()}
   circle(left+9,top+h/2,3.2,palette[r.group]);
   ctx.fillStyle='#fbfaff';ctx.fillText(text,left+w/2+5,top+h/2);
 }
}
function clusterLinks(id){
 const source=anchors[id];
 if(source===undefined)return;
 const a=point(source);
 ctx.save();
 ctx.setLineDash([4,5]);
 for(const edge of graph.nodes[id].adjacent.slice(0,4)){
   const target=anchors[edge.other(id)];
   if(target===undefined)continue;
   const b=point(target);
   if(Math.hypot(a[0]-b[0],a[1]-b[1])>Math.min(W,H)*.62)continue;
   line(a,b,'#e1dcff95',.6+Math.log1p(edge.count)*.26);
   circle(...b,4,dotColor(target),'#eeeaff',1);
 }
 ctx.restore();
}
function similarityLinks(id){
 if(id<0)return;
 const source=screen(projection.centers[id]);
 const ranks=[],selected=point(active);
 ctx.save();
 for(const [rank,[other]] of nearby().entries()){
   const pos=screen(projection.centers[other]);
   const highlight=preview===other;
   ctx.setLineDash([4,4]);
   line(source,pos,highlight?'#fff':'#eeeaffbb',highlight?2.5:1.35);
   ranks.push([other,rank+1,...pos,highlight]);
 }
 ctx.setLineDash([]);
 const placed=[];
 for(const [other,num,u,v,highlight] of ranks){
   if(u<0||v<0||u>W||v>H)continue;
   // Offset only the badge when the selected dot or another rank covers it.
   const angle=Math.atan2(v-selected[1],u-selected[0]);
   let spot;
   for(let d=0;d<=48&&!spot;d+=6){
     for(let j=0;j<(d?16:1);j++){
       const a=angle+j*Math.PI/8,x=u+d*Math.cos(a),y=v+d*Math.sin(a);
       if(x<12||y<64||x>W-12||y>H-(W<580?102:60))continue;
       if(Math.hypot(x-selected[0],y-selected[1])<27||
          placed.some(([a,b])=>Math.hypot(x-a,y-b)<23))continue;
       spot=[x,y];break;
     }
   }
   if(!spot)continue;
   const [x,y]=spot;
   placed.push(spot);
   if(Math.hypot(x-u,y-v)>10){
     line([u,v],spot,'#ffffffbb',1.2);
     circle(u,v,2.5,palette[other],'#fff',1);
   }
   circle(x,y,highlight?12:9,palette[other],highlight?'white':'#10152c',2);
   ctx.font='bold 12px system-ui, sans-serif';ctx.fillStyle='#18182b';
   ctx.fillText(String(num),x,y);
   captions.push([x-10,y-10,20,20,graph.nodes[other].tag]);
 }
 ctx.restore();
}
function mapDraw(){
 const t=active,n=catalog.labels[t],links=new Set(direct.map(r=>r[0]));
 const dots=Array.from({length:catalog.groups.length},()=>[]);
 const highlight=preview>=0?preview:hover>=0?catalog.labels[hover]:n;
 const outlines=enabled('map-outline'),lines=enabled('map-lines'),names=enabled('map-names');
 const rankLinks=projection&&showNearby&&zoom<5;
 if(outlines)drawRegions(highlight);
 if(!projection&&lines&&zoom>=2&&zoom<5)clusterLinks(highlight);
 const factor=clamp(Math.min(W,H)/610,.64,1.1)*Math.pow(zoom,.30);
 const visible=[];
 for(const i of all){
   const [x,y]=point(i);
   if(x<0||x>W||y<0||y>H)continue;
   const r=radius[i]*factor;
   targets.push([i,x,y,r]);
   dots[catalog.labels[i]].push([x,y,r]);
   visible.push(i);
 }
 for(let c=0;c<dots.length;c++){
   if(!dots[c].length)continue;
   ctx.globalAlpha=c===highlight?1:(hover>=0||preview>=0) ? .28:zoom<2 ? .68:.88;
   ctx.beginPath();
   for(const [x,y,r] of dots[c]){ctx.moveTo(x+r,y);ctx.arc(x,y,r,0,TAU)}
   ctx.fillStyle=palette[c];ctx.fill();
 }
 ctx.globalAlpha=1;
 if(rows[t]){
   for(const [x,y,r] of dots[n])circle(x,y,r*1.28,dotColor(t),'#ffffffa0',.9);
   if(lines&&rankLinks)similarityLinks(n);
   if(lines&&!rankLinks){
     direct.forEach(([j],rank)=>{
       const w=graphMap?.scores[t][rank]??.35;
       line(point(t),point(j),'#fffC',.55+2.1*w);
     });
     for(const j of links)circle(...point(j),zoom<2?2.8:4,dotColor(j),'#ffffff',1.2);
   }
   const [x,y]=point(t);
   if(x>=0&&x<=W&&y>0&&y<H){
     circle(x,y,15,'#ffffff26','#fffd',1.3);
     circle(x,y,8,'#171631','#fff',2);
     circle(x,y,5,dotColor(t));
     if(names)caption(t,x,y,true,true,18);
   }
 }
 if(!names)return;
 if(zoom<2){regionLabels();return}
 if(zoom<5&&catalog.named!==undefined)regionLabels();
 const candidates=visible.reverse();
 // Reserve the control strips and space labels independently of point density.
 const used=[];
 const gap=zoom<5?78:zoom<10?51:36;
 const priority=zoom<5?anchors.filter(i=>i!==undefined):[];
 const shown=new Map();
 for(const i of new Set([...links,...priority,...candidates])){
   if(i===t)continue;
   const neighbor=lines&&links.has(i)&&zoom>=5;
   const group=catalog.labels[i];
   if(!links.has(i)&&zoom<5&&shown.get(group)>=2)continue;
   const [x,y]=point(i);
   if(x<20||x>W-20||y<59||y>H-54)continue;
   if(!neighbor&&used.some(([a,b])=>Math.hypot(x-a,y-b)<gap))continue;
   const old=captions.length;
   caption(i,x,y,links.has(i)||anchors[group]===i,false,7,neighbor);
   if(old!==captions.length){used.push([x,y]);shown.set(group,(shown.get(group)||0)+1)}
 }
}
function examples(edge){
 return edge.examples.map(([i,j])=>tags[i]+' ↔ '+tags[j]).join('  /  ');
}
function groupTitle(g,x,y,r,primary){
 const i=primary?active:g.tag;
 const compact=r<57;
 const pair=g.label.split(' · ').slice(0,2).join(' · ');
 const title=g.topic?(compact?g.name:g.label):primary?tags[i]:!compact&&pair.length<11?pair:g.name;
 const font=clamp(r*.185,11,primary?18:15);
 ctx.font='bold '+font+'px system-ui, sans-serif';
 const w=Math.min(2*r+18,Math.max(42,ctx.measureText(title).width+18));
 const h=font+10;
 box(x-w/2,y-h/2,w,h,7,primary?'#fff':'#11162bf5');
 ctx.fillStyle=primary?'#161733':'#fff';
 ctx.fillText(title,x,y,w-10);
 captions.push([x-w/2,y-h/2,w,h,i]);
 if(!compact){
   ctx.font='600 11px system-ui, sans-serif';ctx.fillStyle='#e7efff';
   ctx.fillText(fmt(g.members.length)+'개 태그',x,y+h/2+10);
 }
}
function groupDisc(g,x,y,r,primary){
 const id=g.id,color=palette[id],hot=hover>=0&&catalog.labels[hover]===id;
 const representative=primary?active:g.tag;
 areas.push([representative,x,y,r]);
 circle(x,y,r,'#10152b');
 ctx.globalAlpha=hot ? .26:primary ? .19:.13;
 circle(x,y,r,color);ctx.globalAlpha=1;
 circle(x,y,r,null,color,hot||primary?2.5:1.3);
 if(primary)circle(x,y,r+5,null,'#ffffff45',1);
 const points=new Map(),compact=r<57;
 const strip=compact?16:37;
 const span=Math.max(9,r-strip*.65-4);
 for(const p of graph.members(g)){
   points.set(p.id,[x+p.x*span,y+strip*.53+p.y*span]);
 }
 ctx.globalAlpha=primary ? .51:.38;
 ctx.strokeStyle=color;ctx.lineWidth=primary?1.05:.85;
 ctx.beginPath();
 for(const [a,b] of g.inside){
   ctx.moveTo(...points.get(a));ctx.lineTo(...points.get(b));
 }
 ctx.stroke();ctx.globalAlpha=1;
 for(const [i,[u,v]] of points){
   const size=clamp(radius[i]*span/Math.sqrt(g.members.length)*.19,1.2,5.6);
   circle(u,v,size,color,'#11152b',.55);
   targets.push([i,u,v,size]);
 }
 const [u,v]=points.get(representative);
 circle(u,v,primary?6:3.6,color,'#fff',primary?2:1);
 groupTitle(g,x,y-r+(compact?9:17),r,primary);
}
function groupsDraw(){
 const main=graph.nodes[catalog.labels[active]],neighbors=main.adjacent.slice(0,6);
 const small=W<545, [x,y]=center;
 const space=Math.min(W-20,H-(small?110:123));
 const r=Math.max(22,space*.126),core=r*1.36;
 const alongX=(W/2-r-13)/.866;
 const alongY=H/2-r-(small?58:66);
 const distX=Math.min(alongX,4.2*r);
 const distY=Math.min(alongY,3.6*r);
 const discs=[];
 // Six positions have different radii on narrow screens. Each line runs
 // between the two group boundaries, with its unique pair count in the gap.
 const order=[0,3,1,4,5,2];
 for(let k=0;k<neighbors.length;k++){
   const edge=neighbors[k],g=graph.nodes[edge.other(main.id)];
   const theta=(order[k]*Math.PI/3)-Math.PI/2;
   const dx=Math.cos(theta)*distX,dy=Math.sin(theta)*distY;
   const d=Math.hypot(dx,dy);
   const pos=f=>[x+dx*f/d,y+dy*f/d];
   const a=pos(core+4),b=pos(d-r),mid=pos((core+d-r)/2);
   const color=palette[g.id];
   const width=1.2+Math.sqrt(edge.count/neighbors[0].count)*(small?3.8:6);
   const gradient=ctx.createLinearGradient(...a,...b);
   gradient.addColorStop(0,palette[main.id]);gradient.addColorStop(1,color);
   ctx.globalAlpha=edgeHover===edge?1:.85;
   line(a,b,gradient,width+(edgeHover===edge?2:0));
   ctx.globalAlpha=1;
   edgesOnScreen.push({edge,a,b,mid});
   discs.push([g,x+dx,y+dy,r,false]);
 }
 for(const disc of discs)groupDisc(...disc);
 groupDisc(main,x,y,core,true);
 for(const {edge,mid:[u,v]} of edgesOnScreen){
   const w=small?23:36,h=small?17:23;
   ctx.font='bold '+(small?10:12)+'px system-ui, sans-serif';
   box(u-w/2,v-h/2,w,h,h/2,edgeHover===edge?'#fff':'#171d39');
   ctx.strokeStyle='#ffffff85';ctx.lineWidth=1;ctx.stroke();
   ctx.fillStyle=edgeHover===edge?'#1d2143':'white';ctx.fillText(String(edge.count),u,v,w-4);
 }
}
function overviewDraw(){
 const selected=catalog.labels[active],highlight=hover<0?selected:catalog.labels[hover];
 const featured=new Set(graph.nodes[highlight]?.adjacent.slice(0,6)||[]);
 const neighbors=new Set([...featured].map(e=>e.other(highlight)));
 const points=graph.positions().map(p=>[
   center[0]+(p.x*9900-cx)*scale,center[1]+(p.y*9700-cy)*scale,Math.max(2.5,p.r*scale*4950)
 ]);
 for(const e of graph.backbone){
   if(featured.has(e))continue;
   const [x,y]=points[e.a],[u,v]=points[e.b];
   line([x,y],[u,v],'#bed0ff84',.45+Math.log1p(e.count)*.30);
 }
 for(const e of featured){
   const [x,y]=points[e.a],[u,v]=points[e.b];
   line([x,y],[u,v],palette[e.other(highlight)],1.3+.45*Math.log1p(e.count));
 }
 const order=graph.nodes.slice().sort((a,b)=>b.members.length-a.members.length);
 for(const g of order){
   const [x,y,r]=points[g.id],focus=g.id===highlight||g.id===selected;
   if(x<-r||y<-r||x>W+r||y>H+r)continue;
   const color=palette[g.id];
   circle(x,y,r,'#10162c',color,focus?2.5:1.2);
   ctx.globalAlpha=focus?1:neighbors.has(g.id) ? .95:.72;
   circle(x,y,r,color);ctx.globalAlpha=1;
   if(focus)circle(x,y,r+4,null,'#fff',1.5);
   targets.push([g.tag,x,y,r]);
 }
 const drawn=new Set();
 for(const id of [highlight,selected,...neighbors,...order.map(g=>g.id)]){
   if(id<0||drawn.has(id))continue;
   drawn.add(id);
   const [x,y,r]=points[id],g=graph.nodes[id],i=id===selected?active:g.tag;
   if(x<5||x>W-5||y<45||y>H-40)continue;
   const font=id===selected?14:12;
   const text=zoom>2?g.name+' · '+g.members.length:g.name;
   ctx.font='650 '+font+'px system-ui, sans-serif';
   const w=ctx.measureText(text).width+12,h=font+8;
   const left=clamp(x-w/2,4,W-w-4),top=y-r-h-3<55?y+r+3:y-r-h-3;
   const margin=zoom>1.6||neighbors.has(id)?4:19;
   if(captions.some(([a,b,c,d])=>left<a+c+margin&&left+w+margin>a&&top<b+d+margin&&top+h+margin>b))continue;
   captions.push([left,top,w,h,i]);
   box(left,top,w,h,6,id===selected?'#fff':'#10162ce0');
   ctx.fillStyle=id===selected?'#161735':'#eeeefc';
   ctx.fillText(text,left+w/2,top+h/2);
 }
}
function networkDraw(){
 if(!rows[active])return;
 const [x,y]=center;
 const R=Math.min((W-115)/2,(H-166)/2), arm=Math.min(R*.39,78);
 const occupied=new Set([active,...direct.map(d=>d[0])]),inner=[],outer=[];
 for(let rank=0;rank<direct.length;rank++){
   const [i,count]=direct[rank];
   const a=TAU*rank/direct.length-Math.PI/2;
   const polar=(dist,theta)=>[x+Math.cos(theta)*dist,y+Math.sin(theta)*dist];
   const pos=polar(R-arm*.84,a);
   line(center,pos,'#d8daff97',1+Math.sqrt(count/direct[0][1]));
   inner.push([i,...pos]);
   const children=rows[i][2].filter(([j])=>!occupied.has(j)).slice(0,W<530?1:2);
   children.forEach(([j],k)=>{
     occupied.add(j);
     const p=polar(R,a+(k-(children.length-1)/2)*.46);
     line(pos,p,'#bbb8ff6b',1.2);
     outer.push([j,...p]);
   });
 }
 function node([i,a,b],level){
   const r=radius[i]*2.45+[2,5,9][level];
   targets.push([i,a,b,r+4]);
   circle(a,b,r+6,level?'#dddfff1a':'#ffffff08');
   circle(a,b,r,dotColor(i),level?'#fff':'#fff8',level?2:1);
   caption(i,a,b,level>0,level===2,r+5);
 }
 node([active,x,y],2);inner.forEach(p=>node(p,1));outer.forEach(p=>node(p,0));
}
function draw(){
 frame=0;if(atlas.hidden)return;
 W=view.clientWidth;H=view.clientHeight;
 if(!W||!H)return;
 ratio=Math.min(window.devicePixelRatio||1,2);
 if(view.width!==Math.round(W*ratio)||view.height!==Math.round(H*ratio)){
   view.width=Math.round(W*ratio);view.height=Math.round(H*ratio);
 }
 ctx.setTransform(ratio,0,0,ratio,0,0);ctx.clearRect(0,0,W,H);
 ctx.textAlign='center';ctx.textBaseline='middle';
 center=[W/2,H/2];
 scale=Math.min(W-42,H-84)/20000*zoom;
 targets=[];captions=[];areas=[];edgesOnScreen=[];
 for(let i=14;i<W;i+=24)for(let j=14;j<H;j+=24)circle(i,j,.65,'#ffffff18');
 $('map-scale').textContent=Math.round(100*zoom)+'%';
 $('map-minus').disabled=zoom<=1;$('map-plus').disabled=zoom>=maxZoom;
 if(mode==='all')overviewDraw();
 else if(fixed()&&!rows[active]){
   ctx.fillStyle='#e9ecff';ctx.font='500 14px system-ui';
   ctx.fillText('이 태그는 출현 기록이 없어 연결이 없어요.',W/2,H/2,W-30);
 }else if(mode==='groups')groupsDraw();
 else if(mode==='network')networkDraw();else mapDraw();
 if(hover>=0){
   const hit=targets.find(t=>t[0]===hover);
   if(hit)circle(hit[1],hit[2],hit[3]+4,null,'#fff',1.5);
 }
}
function pick(x,y){
 pickingRegion=null;
 for(const [a,b,w,h,i] of captions)if(a<=x&&x<=a+w&&b<=y&&y<=b+h)return i;
 let best=-1,min=Infinity;
 for(const [i,a,b,r] of targets){
   const d=(x-a)**2+(y-b)**2;
   if(d<=Math.max(7,r+3)**2&&d<min){min=d;best=i}
 }
 if(best<0)for(const [i,a,b,r] of areas)if((x-a)**2+(y-b)**2<=r*r)return i;
 if(best<0&&mode==='cloud'&&enabled('map-outline')){
   const u=(x-center[0])/scale+cx,v=(y-center[1])/scale+cy;
   ctx.save();ctx.resetTransform();
   pickingRegion=rings.find(r=>r.x0<=u&&r.x1>=u&&r.y0<=v&&r.y1>=v&&ctx.isPointInPath(r.path,u,v))||null;
   ctx.restore();
   if(pickingRegion)return pickingRegion.tag;
 }
 return best;
}
function pickEdge(x,y){
 for(const {edge,a,b,mid} of edgesOnScreen){
   if(Math.abs(x-mid[0])<=18&&Math.abs(y-mid[1])<=13)return edge;
   const dx=b[0]-a[0],dy=b[1]-a[1];
   const t=clamp(((x-a[0])*dx+(y-a[1])*dy)/(dx*dx+dy*dy),0,1);
   if(Math.hypot(a[0]+t*dx-x,a[1]+t*dy-y)<7)return edge;
 }
 return null;
}
function position(e){const r=view.getBoundingClientRect();return [e.clientX-r.left,e.clientY-r.top]}
function showTip(x,y){
 const region=pickingRegion;
 const edge=pickEdge(x,y),i=edge?-1:pick(x,y);
 if(i!==hover||edge!==edgeHover||region!==pickingRegion){
   hover=i;edgeHover=edge;drawSoon();
   if(i<0&&!edge){clearHover();return}
   view.style.cursor='pointer';
   if(edge){
     const pair=graph.nodes[edge.a].name+' ↔ '+graph.nodes[edge.b].name;
     tip.replaceChildren(el('b',pair),el('small',fmt(edge.count)+'쌍'),el('p',examples(edge)));
   }else if(mode==='all'||pickingRegion){
     const g=graph.nodes[catalog.labels[i]];
     tip.replaceChildren(el('b',g.label),el('small',fmt(g.members.length)+'개 태그'));
     if(g.topic)tip.append(el('p',g.topic.description));
   }else{
     tip.replaceChildren(el('b',tags[i]),el('small',fmt(df[i])+'편 · 군집 '+(catalog.labels[i]+1)));
     if(mode==='cloud'){
       const group=catalog.groups[catalog.labels[i]];
       tip.append(el('p',group.topic?.name||group.label));
       if(zoom<5&&group.topic)tip.append(el('p',group.topic.description));
     }
   }
   tip.hidden=false;
 }
 if(i>=0||edge){
   tip.style.left=clamp(x+14,6,W-tip.offsetWidth-6)+'px';
   tip.style.top=(y<tip.offsetHeight+18?y+22:y-tip.offsetHeight-15)+'px';
 }
}
function pan(x,y){
 cx=clamp(cx-x/scale,-10000,10000);cy=clamp(cy-y/scale,-10000,10000);
 clearHover();drawSoon();
}
const fingers=new Map();
let moved=false,start,span;
function distance(){const [a,b]=fingers.values();return Math.hypot(a[0]-b[0],a[1]-b[1])}
view.onpointerdown=e=>{
 if(e.button!==0)return;
 if(frame){cancelAnimationFrame(frame);draw()}
 view.setPointerCapture(e.pointerId);start=position(e);fingers.set(e.pointerId,start);
 moved=fingers.size>1;clearHover();
 if(moved)span=distance();
};
view.onpointermove=e=>{
 const p=position(e),[x,y]=p,last=fingers.get(e.pointerId);
 if(!last){if(e.pointerType!=='touch')showTip(x,y);return}
 fingers.set(e.pointerId,p);
 if(fingers.size>1){
   const d=distance(),[a,b]=fingers.values();
   if(span&&d)zoomAt(d/span,(a[0]+b[0])/2,(a[1]+b[1])/2);
   span=d;return;
 }
 if(Math.hypot(x-start[0],y-start[1])>4)moved=true;
 if(moved&&!fixed()){pan(x-last[0],y-last[1]);view.style.cursor='grabbing'}
};
view.onpointerup=e=>{
 if(!fingers.delete(e.pointerId))return;
 clearHover();
 if(!moved){
   const p=position(e);
   if(pickEdge(...p)){showTip(...p);return}
   const i=pick(...p);
   if(i>=0){
     heldPoint=true;
     try{if(mode==='cloud'){if(i!==active)goTag(i)}else choose(i)}
     finally{heldPoint=false}
   }
 }
};
view.onpointercancel=e=>{moved=true;fingers.delete(e.pointerId);clearHover();drawSoon()};
view.onpointerleave=e=>{if(e.pointerType!=='touch'&&(hover>=0||edgeHover)){clearHover();drawSoon()}};
view.addEventListener('wheel',e=>{
 if(fixed()||(!e.ctrlKey&&zoom<=1&&e.deltaY>0))return;
 e.preventDefault();
 zoomAt(Math.exp(-clamp(e.deltaY*(e.ctrlKey ? .013 : .003),-.48,.48)),...position(e));
},{passive:false});
view.onkeydown=e=>{
 if(fixed())return;
 const action={ArrowLeft:()=>pan(48,0),ArrowRight:()=>pan(-48,0),ArrowUp:()=>pan(0,48),ArrowDown:()=>pan(0,-48),
   '+':()=>zoomAt(1.65),'=':()=>zoomAt(1.65),'-':()=>zoomAt(1/1.65),'0':reset}[e.key];
 if(action){e.preventDefault();action()}
};
new ResizeObserver(drawSoon).observe(view);
refreshMap();
})();
