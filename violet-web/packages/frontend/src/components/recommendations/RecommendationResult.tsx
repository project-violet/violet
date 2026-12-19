import { useLayoutEffect, useRef, useState } from 'react';
import { Link } from 'react-router';
import { useTranslation } from 'react-i18next';
import { ChevronLeft, ChevronRight, ChevronUp, EyeOff, GalleryHorizontal, Minimize2, Plus } from 'lucide-react';
import type { RecommendationTerm, RecommendedWork } from '@violet-web/shared';
import type { Display } from '../../pages/recommendation-url';
import { useArticle } from '../../hooks/useArticle';
import { WorkThumbnail } from '../common/WorkThumbnail';
import { ArticleCard } from '../search/ArticleCard';
import { MessageSearchCard } from '../message-search/MessageSearchCard';
import styles from './RecommendationResult.module.css';

// Mined phrases have no spaces. Keep the original punctuation in the quote.
function Quote({ text, term }: { text: string; term: string }) {
  if (!/^[가-힣]{3,7}$/.test(term)) return <>{text}</>;
  const match = new RegExp(term.split('').join('[^가-힣]*')).exec(text);
  if (!match) return <>{text}</>;
  return <>{text.slice(0, match.index)}<mark>{match[0]}</mark>{text.slice(match.index + match[0].length)}</>;
}

interface Props {
  display: Display;
  show: (patch: Partial<Display>) => void;
  work: RecommendedWork;
  terms: RecommendationTerm[];
  onAdd?: () => void;
  onExclude?: () => void;
}

export function RecommendationResult({ display, show, work, terms, onAdd, onExclude }: Props) {
  const { t } = useTranslation();
  const { view, zoom, unfolded } = display;
  const { data: article } = useArticle(view === 'compact' ? 0 : work.articleId);
  const strip = view === 'strip' || (view !== 'compact' && unfolded.includes(work.articleId));
  const rail = useRef<HTMLDivElement>(null);
  const card = useRef<HTMLElement>(null);
  const selected = display.selected[work.articleId];
  const [expanded, setExpanded] = useState(false);
  const match = work.matches.find(m => terms[m.term].text === selected) ?? work.matches[0];
  useLayoutEffect(() => {
    if (strip) scrollPage(match.page);
  }, [strip, match.page]);

  if (view === 'compact') {
    return (
      <article className={styles.frame}>
        <MessageSearchCard zoomOnHover={zoom}
          result={{ ...match, articleId: work.articleId, matchScore: Number(work.score.toFixed(1)) }} />
      </article>
    );
  }

  const visible = expanded ? work.matches : work.matches.slice(0, 3);
  if (!expanded && !visible.includes(match)) visible[2] = match;
  const viewer = '/viewer/' + work.articleId + '?page=' + (match.page + 1);

  const pages = [...new Set(work.matches.map(m => m.page))].sort((a, b) => a - b);
  const position = pages.indexOf(match.page);
  const title = article?.Title || '#' + work.articleId;

  function choose(page: number, term?: number) {
    const selectedTerm = term ?? work.matches.find(m => m.page === page)!.term;
    show({ selected: { ...display.selected, [work.articleId]: terms[selectedTerm].text } });
    if (strip && page === match.page) scrollPage(page);
  }

  function scrollPage(page: number) {
    const track = rail.current;
    const scene = track?.querySelector<HTMLElement>('[data-page="' + page + '"]');
    if (track && scene) {
      track.scrollLeft = scene.offsetLeft - (track.clientWidth - scene.clientWidth) / 2;
    }
  }

  function toggleStrip() {
    show({ unfolded: strip ? unfolded.filter(id => id !== work.articleId) : [...unfolded, work.articleId] });
    requestAnimationFrame(() => {
      card.current?.scrollIntoView({ block: 'nearest' });
    });
  }

  const score = <div className={styles.score} title={t('recommend.score')}>
    <b>{work.score.toFixed(1)}%</b>
    <span>{t('recommend.matches', { n: work.matches.length })}</span>
  </div>;

  const cover = <Link to={'/viewer/' + work.articleId} aria-label={title}>
    <WorkThumbnail articleId={work.articleId} size="compact" />
  </Link>;

  const scenes = <div className={strip ? styles.rail : styles.scene} ref={rail}>
    {(strip ? pages : [match.page]).map(page => {
      const evidence = page === match.page ? match : work.matches.find(m => m.page === page)!;
      return <div key={page} data-page={page} className={styles.frame}>
        <MessageSearchCard zoomOnHover={zoom} showScore={false}
          result={{ ...evidence, articleId: work.articleId, matchScore: work.score }} />
        {strip && <button className={styles.caption} aria-pressed={page === match.page}
          onClick={() => choose(page, evidence.term)}>
          <span>p{page + 1}</span>{terms[evidence.term].text}
        </button>}
      </div>;
    })}
  </div>;

  return (
    <article ref={card} className={styles.card} data-layout={strip ? 'strip' : view}>
      {view === 'pair' && !strip ? (
        <div className={styles.pair}>
          <div>
            {article ? <ArticleCard article={article} compactInfo /> : <div className={styles.fallback}>{cover}#{work.articleId}</div>}
            {score}
          </div>
          {scenes}
        </div>
      ) : (
        <>
          <header className={styles.header}>
            {cover}
            <Link to={'/viewer/' + work.articleId} className={styles.title} title={title}>
              <strong>{title}</strong>
              <small>#{work.articleId}{article?.Files ? ' · ' + article.Files + 'P' : ''}</small>
            </Link>
            {score}
          </header>
          {scenes}
        </>
      )}
      <div className={styles.details}>
        {pages.length > 1 && <div className={styles.navigation}>
          <button disabled={position === 0} aria-label={t('recommend.prevScene')}
            onClick={() => choose(pages[position - 1])}><ChevronLeft size={16} /></button>
          <span>{position + 1} / {pages.length}</span>
          <button disabled={position === pages.length - 1} aria-label={t('recommend.nextScene')}
            onClick={() => choose(pages[position + 1])}><ChevronRight size={16} /></button>
          {view !== 'strip' && <button aria-expanded={strip} onClick={toggleStrip}>
            {strip ? <Minimize2 size={15} /> : <GalleryHorizontal size={15} />}
            {t(strip ? 'recommend.fold' : 'recommend.unfold')}
          </button>}
        </div>}
        <div className={styles.chips}>
          {(strip ? work.matches : visible).map(m => (
            <button key={m.term} aria-pressed={match.term === m.term}
              title={t('recommend.open', { n: m.page + 1 })}
              onClick={() => choose(m.page, m.term)}>
              {terms[m.term].text}
            </button>
          ))}
          {!strip && work.matches.length > 3 && <button className={styles.more} aria-expanded={expanded}
            aria-label={t(expanded ? 'recommend.less' : 'recommend.more')} onClick={() => setExpanded(!expanded)}>
            {expanded ? <ChevronUp size={16} /> : '+' + (work.matches.length - 3)}
          </button>}
        </div>
        <p title={match.text} dir="auto"><Quote text={match.text} term={terms[match.term].text} /></p>
        <footer>
          <Link to={viewer}>{t('recommend.open', { n: match.page + 1 })}</Link>
          <button disabled={!onAdd} onClick={onAdd}><Plus size={14} />{t('recommend.addSeed')}</button>
          <button disabled={!onExclude} onClick={onExclude}><EyeOff size={14} />{t('recommend.exclude')}</button>
        </footer>
      </div>
    </article>
  );
}
