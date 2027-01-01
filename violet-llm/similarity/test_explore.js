const vm=require('node:vm'),fs=require('node:fs'),assert=require('node:assert/strict');
const html=fs.readFileSync(process.argv[2],'utf8');
function elem(){return {value:'',textContent:'',children:[],style:{setProperty(){}},append(...xs){this.children.push(...xs)},replaceChildren(...xs){this.children=xs}}}
const nodes=new Map();
const document={createElement:elem,getElementById(k){if(!nodes.has(k))nodes.set(k,elem());return nodes.get(k)}};
document.getElementById('packed').textContent=html.split('id="packed">')[1].split('</script>')[0];
document.getElementById('limit').value='10';
vm.runInNewContext(html.split('<script>')[1].split('</script>')[0]+`
assert.equal($('title').textContent,'도서관');
assert.equal($('panels').children.length,6);
assert.equal($('metrics').children.length,8);
assert.equal(names[rows('blend',selected)[0][0]],'도서위원');
$('panels').children[0].children[3].onclick();assert.equal($('title').textContent,'도서위원');
$('back').onclick();assert.equal($('title').textContent,'도서관');
$('q').value='여친';$('search').onsubmit({preventDefault(){}});
assert.equal($('title').textContent,'여자친구');
$('q').value='없는어쩌고';$('q').oninput();assert.ok($('note').textContent.includes('없어요'));
$('limit').value='20';$('limit').onchange();
for(let i=0;i<names.length;i++)for(const k of keys){
 const r=rows(k,i);assert.ok(!r.some(([j,x,n])=>j===i||j>=names.length||n>Math.min(df[i],df[j])||x>1||(k!=='svd'&&n<5)));
 assert.ok(r.every((e,a)=>!a||r[a-1][1]>=e[1]));
}
openTag(names[df.indexOf(0)]);assert.equal($('panels').children.length,1);
`,{document,assert,atob});
console.log('Offline catalog tested all tags × six methods, aliases, navigation and empty results');
