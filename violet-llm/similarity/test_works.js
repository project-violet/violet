// Test the actual serialized offline artifact with a minimal DOM.
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const html=fs.readFileSync(process.argv[2],'utf8');
function element(){
 return {children:[],style:{},textContent:'',value:'',append(...el){this.children.push(...el)},replaceChildren(...el){this.children=el},scrollIntoView(){},setAttribute(k,v){this[k]=v}};
}
const nodes=new Map(),document={createElement:element,getElementById(id){if(!nodes.has(id))nodes.set(id,element());return nodes.get(id)}};
const payload=html.split('id="bin">')[1].split('</script>')[0];
const graphMap=html.includes('const graphMap=')?JSON.parse(html.split('const graphMap=')[1].split(';\nif(graphMap)')[0]):null;
document.getElementById('bin').textContent=payload;
if(process.argv[3])assert.ok(Buffer.from(payload,'base64').equals(fs.readFileSync(process.argv[3])));
vm.runInNewContext(html.split('<script>')[1].split('</script>')[0]+`
const input=q=>{$('query').value=q;$('query').oninput();$('form').onsubmit({preventDefault(){}})};
assert.equal($('cards').children.length,10);
assert.equal($('evaluation').children.length,6);
const initial=state.work,first=reps[neighbors[profiles[initial]*30]&131071];
assert.ok(profiles[initial]>=0);
$('cards').children[0].children[1].onclick();
assert.equal(state.work,first);
$('back').onclick();assert.equal(state.work,initial);
for(const i of [1,2,0]){$('method').value=String(i);$('method').onchange();assert.equal($('cards').children.length,10)}
const target=reps.find(w=>w!==initial&&meta[w][0]&&/[가-힣]/.test(meta[w][0]));
input(String(ids[target]));assert.equal(state.work,target);
assert.equal($('cards').children[0].children[1].textContent,title(reps[neighbors[profiles[target]*30]&131071]));
input(title(target));assert.ok(fold(title(state.work)+' '+meta[state.work][1]).includes(fold(title(target))));
goWork(profiles.indexOf(-1));assert.equal($('cards').children.length,0);
$('tags').onclick();assert.equal(tags[state.tag],'도서관');assert.equal($('cards').children.length,10);
for(const k of ['96','192','320']){
 const size=$('focus').children[0].children[1].children[0];
 size.value=k;size.onchange();assert.equal(state.size,k);
 const g=clusters[k];const members=g.groups.flatMap(x=>x.members);
 assert.equal(new Set(members).size,df.filter(n=>n>0).length);
 assert.ok(g.groups.every((x,i)=>x.members.every(t=>g.labels[t]===i)));
}
input('여친');assert.equal(tags[state.tag],'여자친구');
input('학교');assert.equal(tags[state.tag],'학교');
$('pager').children[2].onclick();assert.equal(state.page,1);
$('cards').children[0].children[1].onclick();assert.equal(state.mode,'work');assert.equal($('cards').children.length,10);
$('back').onclick();assert.equal(state.page,1);
goTag(df.indexOf(0));assert.equal($('cards').children.length,0);
if(graphMap?.levels.g192?.named){
 const level=graphMap.levels.g192;
 clusters.g192=level;
 change({size:'g192'});
 const named=level.groups.filter(g=>g.topic);
 assert.equal(named.length,level.named);
 const g=named.find(g=>!lookup.has(fold(g.topic.name)));
 if(g){
   input(g.topic.name);
   assert.equal(state.tag,g.members[0]);
   assert.equal($('focus').children[0].children[1].children[1].value,String(level.labels[state.tag]));
 }
 input('도서관');assert.equal(tags[state.tag],'도서관');
}
for(let i=0;i<reps.length;i++)for(let m=0;m<3;m++){
 const neighborsSeen=new Set();
 for(let j=0;j<10;j++){
    const code=neighbors[(i*3+m)*10+j],p=code&131071;
    assert.ok(p!==i&&p<reps.length&&offsets[p+1]-offsets[p]>=5);
    neighborsSeen.add(p);
 }
 assert.equal(neighborsSeen.size,10);
}
`,{document,assert,atob,graphMap});
console.log('Work lookup, title search, recommendations, cluster navigation, alias search, pagination and packed neighbors passed');
