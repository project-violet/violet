// Offline smoke check for the report. Run after lex_store.py.
const fs = require('node:fs');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const path = require('node:path');
const report = path.join(__dirname, '../outputs/discovery/engine/lex-trial-1/index.html');
const nodes = new Map();
function element(){
  return {children:[], style:{}, value:'', append(...xs){this.children.push(...xs)},
          replaceChildren(...xs){ this.children=xs }};
}
const document = {createElement:element,getElementById(id){
  if(!nodes.has(id))nodes.set(id,element());
  return nodes.get(id);
}};
const script=fs.readFileSync(report,'utf8').split('<script>')[1].split('</script>')[0];
vm.runInNewContext(script + `
function openTab(label){$('tabs').children.find(b=>b.textContent===label).onclick()}
for(let i=0; i<2; i++){
 $('switch').children[i].onclick();
 for(const a of 'ABC'){
   $('arm').value=a;
   openTab('표본 전체');
   assert.equal($('count').textContent,'표본 전체 · '+s.arms[pool][a].budget+'건');
   openTab('양쪽 일치');
   assert.equal($('count').textContent,'양쪽 일치 · '+s.arms[pool][a].agreed+'건');
 }
}
for(const b of $('tabs').children) b.onclick();
openTab('신규 대표어');
assert.equal($('count').textContent,'신규 대표어 · '+s.result['신규 대표어']+'건');
openTab('긴 표현');
assert.equal($('count').textContent,'긴 표현 · 79건');
openTab('오타 대조군');
assert.equal($('count').textContent,'오타 대조군 · 41건');
openTab('사전 조회');
$('q').value='메니저'; refresh();
assert.ok($('ex').textContent.includes('매니저'));
assert.equal(dict['전여친'],'전여자친구');
assert.notEqual(dict['전여친'],dict['여친']);
`,{document,assert});
console.log('Report checks passed');
