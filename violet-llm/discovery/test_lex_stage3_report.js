// Offline DOM smoke test for the generated stage 3 report.
const fs=require('node:fs');
const vm=require('node:vm');
const assert=require('node:assert/strict');
const path=require('node:path');
const file=path.join(__dirname,'../outputs/discovery/engine/lex-stage3/index.html');
const html=fs.readFileSync(file,'utf8');
const nodes=new Map();
function element(){return {children:[],value:'',append(...xs){this.children.push(...xs)},
  replaceChildren(...xs){this.children=xs}}}
const document={createElement:element,getElementById(id){
  if(!nodes.has(id))nodes.set(id,element());
  return nodes.get(id);
}};
assert.ok(!html.includes('__PAYLOAD__'));
vm.runInNewContext(html.split('<script>')[1].split('</script>')[0]+`
function change(id,value){$(id).value=value;$(id).oninput()}
function count(){return parseInt($('count').textContent)}
assert.equal($('summary').children.length,6);
assert.equal($('group').value,'validate');
assert.equal(count(),469);
assert.equal($('list').children.length,40);
$('next').onclick();assert.equal(page,1);
$('prev').onclick();assert.equal(page,0);
for(const [g,results] of Object.entries(s.groups)){
  change('group',g);change('arm','');
  for(const [mode,n] of Object.entries({all:results.after.n,proposal:results.after.proposed,
    lost:results.after.lost,kept:results.after.kept,bad:results.after.unmatched,removed:results.after.removed,
    spelling:results.spelling})){
    change('mode',mode);assert.equal(count(),n);
  }
  if(s.arms[g])for(const a of 'ABC'){
    change('arm',a);change('mode','proposal');
    assert.equal(count(),s.arms[g][a].after.proposed);
  }
}
change('group','validate');change('mode','lost');change('query','진흙투성이');
assert.equal(count(),1);
change('query','없는표현입니다');assert.equal(count(),0);
change('query','');change('mode','all');change('group','');assert.equal(count(),2029);
`,{document,assert});
console.log('Stage 3 report checks passed');
