import { useEffect, useMemo, useState } from 'react';
import { NavLink } from 'react-router';
import { useTranslation } from 'react-i18next';
import {
  Activity,
  Telescope,
  Beaker,
  Bookmark,
  BrainCircuit,
  Clock3,
  Download,
  Flame,
  Home,
  Map as MapIcon,
  Menu,
  MessageSquare,
  Monitor,
  Moon,
  Network,
  Scissors,
  Settings,
  Sparkles,
  Sun,
  UsersRound,
  X,
} from 'lucide-react';
import { useLocation } from 'react-router';
import { useAppStore } from '../../stores/app-store';
import { useTagMapStatus } from '../../hooks/useTagMap';
import { isRouteAvailable } from '../../api/client';
import { useMediaQuery } from '../../hooks/useMediaQuery';
import { DiscordIcon } from '../icons/DiscordIcon';
import { GithubIcon } from '../icons/GithubIcon';
import styles from './BottomNav.module.css';

interface NavItem {
  to: string;
  labelKey: string;
  icon: typeof Home;
  feature?: 'ai' | 'message' | 'llm';
}

const navItems: NavItem[] = [
  { to: '/', labelKey: 'nav.home', icon: Home },
  { to: '/history', labelKey: 'nav.history', icon: Clock3 },
  { to: '/bookmarks', labelKey: 'nav.bookmarks', icon: Bookmark },
  { to: '/settings', labelKey: 'nav.settings', icon: Settings },
];

const tabletItems: NavItem[] = [
  { to: '/crop-bookmarks', labelKey: 'nav.cropBookmarks', icon: Scissors },
  { to: '/downloads', labelKey: 'nav.downloads', icon: Download },
  { to: '/message-search', labelKey: 'nav.messageSearch', icon: MessageSquare, feature: 'message' },
];

const moreItems: NavItem[] = [
  { to: '/hot', labelKey: 'nav.hot', icon: Flame },
  ...tabletItems,
  { to: '/recommendations', labelKey: 'nav.recommendations', icon: Telescope, feature: 'message' },
  { to: '/ai-search', labelKey: 'nav.aiSearch', icon: Sparkles, feature: 'ai' },
  { to: '/llm-search', labelKey: 'nav.llmSearch', icon: BrainCircuit, feature: 'llm' },
  { to: '/tag-map', labelKey: 'nav.tagMap', icon: MapIcon },
  { to: '/keyword-graph', labelKey: 'nav.keywordGraph', icon: Network },
  { to: '/work-experiment', labelKey: 'nav.workExperiment', icon: Beaker },
  { to: '/author-similarity', labelKey: 'nav.authorSimilarity', icon: UsersRound },
  { to: '/activity', labelKey: 'nav.activity', icon: Activity },
];

export function BottomNav() {
  const { t } = useTranslation();
  const { data: hasMap } = useTagMapStatus();
  const location = useLocation();
  const hasRoomForShortcuts = useMediaQuery('(min-width: 600px)');
  const [isMoreOpen, setIsMoreOpen] = useState(false);
  const {
    aiSearchEnabled,
    messageSearchEnabled,
    llmSearchEnabled,
    themeMode,
    setThemeMode,
  } = useAppStore();
  const visibleNavItems = (hasRoomForShortcuts
    ? [...navItems.slice(0, -1), ...tabletItems, navItems[navItems.length - 1]]
    : navItems).filter((item) => isRouteAvailable(item.to)
      && (item.feature !== 'message' || messageSearchEnabled));
  const visibleMoreItems = useMemo(
    () => moreItems.filter((item) =>
      isRouteAvailable(item.to)
      && (item.to !== '/tag-map' || hasMap)
      && (!hasRoomForShortcuts || !tabletItems.some((shortcut) => shortcut.to === item.to))
      && (item.feature !== 'ai' || aiSearchEnabled)
      && (item.feature !== 'message' || messageSearchEnabled)
      && (item.feature !== 'llm' || llmSearchEnabled)
    ),
    [aiSearchEnabled, llmSearchEnabled, messageSearchEnabled, hasRoomForShortcuts, hasMap],
  );
  const isMoreActive = visibleMoreItems.some((item) => item.to === location.pathname);

  useEffect(() => {
    setIsMoreOpen(false);
  }, [location.pathname]);

  return (
    <>
      {isMoreOpen && (
        <div className={styles.moreLayer}>
          <button
            type="button"
            className={styles.backdrop}
            onClick={() => setIsMoreOpen(false)}
            aria-label={t('search.collapseTags')}
          />
          <section className={styles.moreSheet} role="dialog" aria-modal="true" aria-label={t('nav.more')}>
            <div className={styles.moreHeader}>
              <strong>{t('nav.more')}</strong>
              <button
                type="button"
                className={styles.closeButton}
                onClick={() => setIsMoreOpen(false)}
                aria-label={t('nav.more')}
              >
                <X size={20} aria-hidden="true" />
              </button>
            </div>
            <div className={styles.moreGrid}>
              {visibleMoreItems.map((item) => {
                const Icon = item.icon;
                return (
                  <NavLink
                    key={item.to}
                    to={item.to}
                    onClick={() => setIsMoreOpen(false)}
                    className={({ isActive }) =>
                      `${styles.moreLink} ${isActive ? styles.moreLinkActive : ''}`
                    }
                  >
                    <Icon size={21} aria-hidden="true" />
                    <span>{t(item.labelKey)}</span>
                  </NavLink>
                );
              })}
            </div>
            <div className={styles.moreUtilities}>
              <div className={styles.themeToggle} aria-label="Theme">
                <button
                  type="button"
                  className={`${styles.themeButton} ${themeMode === 'light' ? styles.themeButtonActive : ''}`}
                  onClick={() => setThemeMode('light')}
                  aria-label="Light"
                >
                  <Sun size={18} aria-hidden="true" />
                </button>
                <button
                  type="button"
                  className={`${styles.themeButton} ${themeMode === 'dark' ? styles.themeButtonActive : ''}`}
                  onClick={() => setThemeMode('dark')}
                  aria-label="Dark"
                >
                  <Moon size={18} aria-hidden="true" />
                </button>
                <button
                  type="button"
                  className={`${styles.themeButton} ${themeMode === 'system' ? styles.themeButtonActive : ''}`}
                  onClick={() => setThemeMode('system')}
                  aria-label="System"
                >
                  <Monitor size={18} aria-hidden="true" />
                </button>
              </div>
              <div className={styles.socialLinks}>
                <a
                  href="https://discord.com/invite/fqrtRxC"
                  target="_blank"
                  rel="noopener noreferrer"
                  className={styles.socialLink}
                >
                  <DiscordIcon size={18} />
                  <span>Discord</span>
                </a>
                <a
                  href="https://github.com/project-violet/violet"
                  target="_blank"
                  rel="noopener noreferrer"
                  className={styles.socialLink}
                >
                  <GithubIcon size={18} />
                  <span>GitHub</span>
                </a>
              </div>
            </div>
          </section>
        </div>
      )}
      <nav className={styles.nav} aria-label={t('app.name')}>
        <div className={styles.navInner}>
          {visibleNavItems.map((item) => {
            const Icon = item.icon;
            return (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.to === '/'}
                aria-label={t(item.labelKey)}
                className={({ isActive }) =>
                  `${styles.link} ${isActive ? styles.active : ''}`
                }
              >
                <span className={styles.iconWrap}>
                  <Icon size={21} strokeWidth={2.1} aria-hidden="true" />
                </span>
                <span className={styles.label}>{t(item.labelKey)}</span>
              </NavLink>
            );
          })}
          <button
            type="button"
            className={`${styles.link} ${styles.moreButton} ${isMoreActive || isMoreOpen ? styles.active : ''}`}
            onClick={() => setIsMoreOpen((value) => !value)}
            aria-expanded={isMoreOpen}
            aria-label={t('nav.more')}
          >
            <span className={styles.iconWrap}>
              <Menu size={21} strokeWidth={2.1} aria-hidden="true" />
            </span>
            <span className={styles.label}>{t('nav.more')}</span>
          </button>
        </div>
      </nav>
    </>
  );
}
