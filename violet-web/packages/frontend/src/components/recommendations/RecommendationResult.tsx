import { useState } from 'react';
import { Link } from 'react-router';
import { useTranslation } from 'react-i18next';
import { EyeOff, Plus } from 'lucide-react';
import type { RecommendationTerm, RecommendedWork } from '@violet-web/shared';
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
  work: RecommendedWork;
  terms: RecommendationTerm[];
  onAdd?: () => void;
  onExclude?: () => void;
}

export function RecommendationResult({ work, terms, onAdd, onExclude }: Props) {
  const { t } = useTranslation();
  const { data: article } = useArticle(work.articleId);
  const [selected, setSelected] = useState<string>();
  const match = work.matches.find(m => terms[m.term].text === selected) ?? work.matches[0];
  const viewer = '/viewer/' + work.articleId + '?page=' + (match.page + 1);

  return (
    <article className={styles.card}>
      <div className={styles.pair}>
        <div>
          {article
            ? <ArticleCard article={article} />
            : <Link to={'/viewer/' + work.articleId} className={styles.fallback}>
                <WorkThumbnail articleId={work.articleId} />#{work.articleId}
              </Link>}
          <div className={styles.score} title={t('recommend.score')}>
            <b>{work.score.toFixed(1)}%</b>
            <span>{t('recommend.matches', { n: work.matches.length })}</span>
          </div>
        </div>
        <MessageSearchCard key={match.page} showScore={false}
          result={{ ...match, articleId: work.articleId, matchScore: work.score }} />
      </div>
      <div className={styles.details}>
        <div className={styles.chips}>
          {work.matches.map(m => (
            <button key={m.term} aria-pressed={match.term === m.term}
              onClick={() => setSelected(terms[m.term].text)}>
              {terms[m.term].text} <span>p{m.page + 1}</span>
            </button>
          ))}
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
