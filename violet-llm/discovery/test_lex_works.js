// Offline DOM smoke test on the exported corpus, without a browser or server.
const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const assert=require('node:assert/strict');
const dir=process.argv[2]||path.join(__dirname,'../outputs/discovery/snapshots/v0.1.0/lex-works-all');
const html=fs.readFileSync(path.join(dir,'index.html'),'utf8');
const nodes=new Map();
function element(){
  return {children:[],value:'',append(...x){this.children.push(...x)},replaceChildren(...x){this.children=x},scrollIntoView(){}};
}
const document={createElement:element,getElementById(id){
 if(!nodes.has(id))nodes.set(id,element());return nodes.get(id);
}};
document.getElementById('packed').textContent=html.split('id="packed">')[1].split('</script>')[0];
document.getElementById('scope').value='all';
document.getElementById('sort').value='id';
const raw=process.argv[3]?fs.readFileSync(process.argv[3]):null;
vm.runInNewContext(html.split('<script>')[1].split('</script>')[0]+ `
const change=(id,v)=>{$(id).value=v;$(id).oninput()};
assert.equal(found.length,s.works);
assert.equal(freq.reduce((a,b)=>a+b),s.pairs);
assert.equal(extra.reduce((a,b)=>a+b),s.added);
assert.equal($('results').children.length,10);
$('pager').children[2].onclick();assert.equal(page,1);
$('foot').children[0].onclick();assert.equal(page,0);
change('q','임신');assert.equal(found.length,24395);
assert.equal($('results').children[0].children[1].children[0].textContent,'임신');
const id=String(data[offsets[found[0]]]);
change('id',id);assert.equal(found.length,1);
change('id','0');assert.equal(found.length,0);
change('id','');change('q','여친');assert.ok(active.has(names.indexOf('여자친구')));
const firstCount=found.length;
change('q','여친 임신');assert.ok(found.length>0 && found.length<firstCount);
toggle(lookup.get('임신'));assert.equal(found.length,firstCount);
change('q','여친 여자친구');assert.equal(found.length,firstCount);
change('q','없는표기입니다');assert.equal(found.length,0);
change('q','임');assert.ok($('suggest').children.length);
$('suggest').children[0].onclick();assert.ok(found.length);
$('clear').onclick();change('scope','added');assert.equal(found.length,s.gained_works);
change('sort','gain');const top=$('results').children[0];
top.children[2].onclick();assert.equal(top.children[1].children.length,gains[found[0]]);
for(const chip of top.children[1].children)assert.ok(chip.className.includes('gain'));
top.children[1].children[0].onclick();assert.equal(found.length,extra[[...active][0]]);
change('scope','empty');assert.equal(found.length,s.empty_works);
$('clear').onclick();change('sort','size');assert.equal(data[offsets[found[0]]+2],s.max);
if(raw){
 const byID=new Map();
 let i=0;
 while(i<raw.length){
    byID.set(raw.readUInt32LE(i),i);
    i+=12+raw.readUInt32LE(i+8)*17;
 }
 assert.equal(i,raw.length);
 for(let w=0;w<s.works;w++){
    const k=offsets[w];
    i=byID.get(data[k]);assert.ok(byID.delete(data[k]));
    for(let j=0;j<3;j++)assert.equal(data[k+j],raw.readUInt32LE(i+j*4));
    i+=12;
    for(let j=k+3;j<k+3+data[k+2];j++,i+=17){
      assert.equal(data[j]&32767,raw.readUInt16LE(i));
      assert.equal((data[j]>>>15)&1,1-raw[i+16]);
      const [hits,first]=evidence(j);
      assert.equal(hits,raw.readUInt32LE(i+4));assert.equal(first,raw.readUInt32LE(i+12));
    }
 }
 assert.equal(byID.size,0);
}
`,{document,assert,atob,raw});
console.log('Passed catalog searches, aliases, intersections, added and empty filters, display, sort and pagination.',raw?'All packed evidence verified.':'');
