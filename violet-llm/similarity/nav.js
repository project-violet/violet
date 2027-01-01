// Loaded only by serve.py. Fragments keep the current selection in the browser.
(() => {
  const params = new URLSearchParams(location.hash.slice(1));
  const related = location.pathname === '/related';
  const header = document.querySelector('header');
  const nav = header.querySelector('nav') || document.createElement('nav');
  nav.setAttribute('aria-label', '탐색 방식');
  const link = label => {
    const a = document.createElement('a');
    a.textContent = label;
    nav.append(a);
    return a;
  };
  if (related) {
    header.firstElementChild.append($('context'));
    header.append(nav);
    const work = link('유사 작품'), group = link('태그 군집'), current = link('연관 태그');
    current.className = 'on';
    current.setAttribute('aria-current', 'page');
    if (lookup.has(params.get('tag'))) openTag(params.get('tag'), false);
    function update() {
      params.set('tag', names[selected]);
      for (const [a, path] of [[work, '/'], [group, '/clusters'], [current, '/related']]) {
        a.href = path + '#' + params;
      }
      history.replaceState(null, '', current.href);
    }
    new MutationObserver(update).observe($('title'), {childList:true});
    update();
  } else {
    const compare = link('연관 태그');
    const work = byID.get(Number(params.get('work')));
    const tag = lookup.get(params.get('tag'));
    if (work !== undefined) state.work = work;
    if (tag !== undefined) state.tag = tag;
    if (Object.hasOwn(clusters,params.get('size'))) state.size = params.get('size');
    if (clusters.g192 && params.get('layout') === 'fa2') state.layout = 'fa2';
    if ($('map-similarity') && !$('map-similarity').hidden && params.get('layout') === 'similarity') state.layout = 'similarity';
    if (['0','1','2'].includes(params.get('method'))) state.method = Number(params.get('method'));
    if (location.pathname === '/clusters') state.mode = 'tag';
    render();
    function update() {
      const path = state.mode === 'tag' ? '/clusters' : '/';
      const selection = new URLSearchParams({work:ids[state.work], tag:tags[state.tag],
                                             size:state.size, method:state.method});
      const view = $('map-modes')?.dataset.view;
      if (['fa2','similarity'].includes(state.layout)) selection.set('layout', state.layout);
      if (state.mode === 'tag' && view) {
        selection.set('view', view);
      }
      compare.href = '/related#' + selection;
      history.replaceState(null, '', path + '#' + selection);
    }
    new MutationObserver(update).observe($('focus'), {childList:true});
    if ($('map-modes')) new MutationObserver(update).observe($('map-modes'), {attributeFilter:['data-view']});
    update();
  }
})();
