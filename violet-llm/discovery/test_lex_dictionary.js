const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const assert=require('node:assert/strict');
const scale=process.argv[2];
const html=fs.readFileSync(scale||path.join(__dirname,'../outputs/discovery/engine/lex-dictionary/index.html'),'utf8');
const nodes=new Map();
function element(){return {value:'',children:[],append(...children){this.children.push(...children)},
  replaceChildren(...children){this.children=children},setAttribute(name,value){this[name]=value}}}
const document={createElement:element,createElementNS:element,getElementById(id){
  if(!nodes.has(id))nodes.set(id,element());
  return nodes.get(id);
}};
assert.ok(!html.includes('__PAYLOAD__'));
vm.runInNewContext(html.split('<script>')[1].split('</script>')[0]+`
const change=(id,v)=>{$(id).value=v;$(id).oninput()};
const n=()=>Number($('count').textContent.split('개')[0].replaceAll(',',''));
assert.equal(selected,'임신');
assert.equal($('detail').children[0].children[0].textContent,'임신');
assert.ok(adj.get('임신').some(([k,w])=>k==='하위'&&w==='첫임신'));
const g=graph('임신',adj.get('임신')).children[0];
g.children.find(e=>e['aria-label']==='하위 첫임신').onclick();
assert.equal(selected,'첫임신');
openTerm('고교생');assert.equal($('detail').children[0].children[0].textContent,'고등학생');
openTerm('여친');assert.equal($('detail').children[0].children[0].textContent,'여자친구');
openTerm('전여친');assert.equal($('detail').children[0].children[0].textContent,'전여자친구');
change('find','없는표기입니다');assert.equal(selected,'');
$('clear').onclick();assert.equal($('size').textContent,fmt(s.forms)+'개');
$('more').onclick();assert.equal(leftPage,1);$('back').onclick();assert.equal(leftPage,0);
change('scope','syn');assert.equal($('size').textContent,s.synonyms+'개');
for(const [i,count] of (s.scale?[[1,s.synonyms],[2,link.length],[3,s.graph.selected],[4,100000]]:[[1,47],[2,118],[3,848],[4,2029]])){
 buttons[i].onclick();assert.equal(n(),count);$('next').onclick();assert.equal(listPage,1);
 $('prev').onclick();assert.equal(listPage,0);
}
if(s.scale){
 assert.equal($('delta').hidden,false);
 change('category','신규 대표어');assert.equal(n(),s.concepts-s.old_concepts);
 switchTab(0);change('scope','fresh');assert.equal($('size').textContent,fmt(s.concepts-s.old_concepts)+'개');
}else{
change('category','원형 미등록');assert.equal(n(),11);
switchTab(3);change('category','확인');assert.equal(n(),93);
}
switchTab(2);change('category','구분');assert.equal(n(),14);
switchTab(1);change('q','고교생');assert.equal(n(),1);
openTerm('학생');assert.equal(selected,'학생');
`,{document,assert});
console.log('Offline search, navigation, filters and graph checks passed');
