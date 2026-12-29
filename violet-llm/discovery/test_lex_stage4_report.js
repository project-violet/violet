// DOM smoke test for the local report, including search outside the default view.
const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const assert=require('node:assert/strict');
const file=path.join(__dirname,'../outputs/discovery/engine/lex-stage4/index.html');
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
function count(){return parseInt($('info').textContent.split(' · ')[1])}
assert.equal($('summary').children.length,5);
assert.equal(count(),s.review.n);
$('reset').onclick();change('query','꼬집');
assert.equal($('mode').value,'all');
assert.ok(count()>0);
$('reset').onclick();
assert.equal(count(),2437);
$('next').onclick();assert.equal(page,1);
$('prev').onclick();assert.equal(page,0);
for(const [g,n] of Object.entries({main:1988,known:41,audit:108,rejected:300,normal:274,trim:167})){
  change('scope',g);assert.equal(count(),n)
}
change('scope','');
for(const key of Object.keys(modes))change('mode',key);
change('mode','risk');assert.equal(count(),s.unsupported.pool_rejected);
change('mode','outside');assert.equal(count(),s.review.outside);
$('list').children[0].children[0].children[0].onclick();
assert.ok($('detail').children.length>4);
change('query','없는표현입니다');assert.equal(count(),0);
`,{document,assert});
console.log('Stage 4 report checks passed');
