import { useImperativeHandle, useLayoutEffect, useRef, useState, type Ref } from 'react';
import { Focus, Minus, Plus, Scan } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import type { MapQuery, TagAtlas } from '@violet-web/shared';
import type { Taste } from './taste';
import styles from '../../pages/TagMapPage.module.css';

type XY = [number, number];
export interface TagCanvasHandle {
  focusGroup: (id: number) => void;
  reset: () => void;
}
interface Props {
  ref?: Ref<TagCanvasHandle>;
  atlas: TagAtlas;
  taste: Taste | null;
  sharedTags?: number[];
  active: number | undefined;
  selection?: MapQuery;
  onGroup: (id: number) => void;
  related: number[];
  preview: number;
  outlines: boolean;
  names: boolean;
  lines: boolean;
  onPick: (id: number) => void;
}
type Tools = TagCanvasHandle & { draw: () => void; zoom: (factor: number) => void; focus: () => void };
const clamp = (x: number, min: number, max: number) => Math.max(min, Math.min(x, max));
const tau = Math.PI * 2;
const evidenceOpacity = [0.38, 0.7, 0.98];
const bucketsPerColor = evidenceOpacity.length * 2; // Each sample size has a focused and an unfocused state.

export function TagCanvas(props: Props) {
  const { t } = useTranslation();
  const canvas = useRef<HTMLCanvasElement>(null);
  const hint = useRef<HTMLDivElement>(null);
  const tools = useRef<Tools | null>(null);
  const current = useRef(props);
  const translator = useRef(t);
  const [percent, setPercent] = useState(100);
  const { atlas } = props;
  useImperativeHandle(props.ref, () => ({
    focusGroup: (id) => tools.current?.focusGroup(id),
    reset: () => tools.current?.reset(),
  }), []);
  useLayoutEffect(() => {
    translator.current = t;
    if (props.taste !== current.current.taste && hint.current) hint.current.hidden = true;
    current.current = props;
    tools.current?.draw();
  }, [props, t]);

  useLayoutEffect(() => {
    const surface = canvas.current!;
    const tip = hint.current!;
    const ctx = surface.getContext('2d')!;
    const { points, groups } = atlas;
    const ids = points.flatMap((p, i) => (p ? [i] : [])).sort((a, b) => points[b]![1] - points[a]![1]);
    const radii = points.map((p) => (p ? 0.6 + Math.log10(1 + p[1]) * 0.4 : 0));
    const anchors = groups.map((g) => g.members[0]);
    const islands = atlas.rings.map(({ loop, ...r }) => {
      const path = new Path2D();
      let [a, b] = loop[loop.length - 1];
      path.moveTo((a + loop[0][0]) / 2, (b + loop[0][1]) / 2);
      for (let k = 0; k < loop.length; k++) {
        const [x, y] = loop[k],
          [u, v] = loop[(k + 1) % loop.length];
        path.quadraticCurveTo(x, y, (x + u) / 2, (y + v) / 2);
      }
      path.closePath();
      return { ...r, path };
    });
    for (const r of [...islands].reverse()) anchors[r.group] = r.tag;

    let w = 0,
      h = 0,
      scale = 1,
      zoom = 1,
      cx = 0,
      cy = 0,
      frame = 0,
      hover = -1;
    let selected = current.current.active;
    let visible: number[] = [];
    let labels: [number, number, number, number, number, boolean][] = [];
    const screen = (id: number): XY => {
      const p = points[id]!;
      return [(p[3] - cx) * scale + w / 2, (p[4] - cy) * scale + h / 2];
    };
    function circle(x: number, y: number, r: number, color: string, stroke?: string, width = 1) {
      ctx.beginPath();
      ctx.arc(x, y, r, 0, tau);
      ctx.fillStyle = color;
      ctx.fill();
      if (stroke) {
        ctx.strokeStyle = stroke;
        ctx.lineWidth = width;
        ctx.stroke();
      }
    }
    function link(a: XY, b: XY, color: string, width: number) {
      ctx.beginPath();
      ctx.moveTo(...a);
      ctx.lineTo(...b);
      ctx.strokeStyle = color;
      ctx.lineWidth = width;
      ctx.stroke();
    }
    function request() {
      if (!frame) frame = requestAnimationFrame(draw);
    }
    function clear() {
      hover = -1;
      tip.hidden = true;
      surface.style.cursor = 'grab';
    }
    function draw() {
      frame = 0;
      w = surface.clientWidth;
      h = surface.clientHeight;
      if (!w || !h) return;
      const { active, preview, related, names, outlines, lines, taste, selection } = current.current;
      if (selected !== active) {
        selected = active;
        clear();
        if (active !== undefined && zoom > 1) {
          cx = points[active]![3];
          cy = points[active]![4];
        }
      }
      const ratio = Math.min(2, window.devicePixelRatio || 1);
      if (surface.width !== Math.round(w * ratio) || surface.height !== Math.round(h * ratio)) {
        surface.width = Math.round(w * ratio);
        surface.height = Math.round(h * ratio);
      }
      scale = (Math.max(1, Math.min(w - 32, h - 54)) / 20800) * zoom;
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
      ctx.clearRect(0, 0, w, h);
      setPercent(Math.round(zoom * 100));
      const light = document.documentElement.dataset.theme === 'light';
      const css = getComputedStyle(surface);
      const color = (v: string) => css.getPropertyValue('--color-' + v).trim();
      const bg = color('bg-elevated'),
        fg = color('text');
      const palette = groups.map((g) => 'hsl(' + g.hue + ' 78% ' + (light ? 39 : 70) + '%)');
      const heat = taste ? [0, 1, 2, 3, 4].map((i) => css.getPropertyValue('--taste-' + i).trim()) : [];
      const ink = (id: number) => taste ? heat[taste.tags[id].band] : palette[points[id]![2]];
      const group = active === undefined ? -1 : points[active]![2];
      const hot = preview >= 0 ? preview : hover >= 0 ? points[hover]![2] : group;
      const dim = hover >= 0 || preview >= 0;
      const chosenTags = new Set(selection?.tags);
      const chosenGroups = new Set(selection?.groups);
      const highlighted = new Set([...chosenGroups, ...Array.from(chosenTags, id => points[id]![2]), group, hot]);
      if (outlines) {
        ctx.save();
        ctx.translate(w / 2 - cx * scale, h / 2 - cy * scale);
        ctx.scale(scale, scale);
        for (const r of islands) {
          const highlight = highlighted.has(r.group);
          const ranked = !!taste?.ranks[r.group];
          const strength = taste ? clamp(taste.groups[r.group] - 1, 0, 1) : 0;
          const muted = dim && !highlight;
          const tint = chosenGroups.has(r.group) ? color('primary') :
            !taste || highlight ? palette[r.group] : ranked ? heat[4] : heat[strength > 0.5 ? 3 : strength > 0 ? 2 : 0];
          ctx.fillStyle = ctx.strokeStyle = tint;
          const fill = highlight ? 0.34 : ranked ? 0.28 : taste ? 0.025 + 0.09 * strength : 0.15;
          ctx.globalAlpha = muted ? fill * 0.35 : fill;
          ctx.fill(r.path);
          if (highlight || ranked) {
            // A broad outer stroke stays legible over a dense cloud without blurring the dots.
            ctx.globalAlpha = muted ? 0.08 : 0.24;
            ctx.lineWidth = (highlight ? 10 : 8) / scale;
            ctx.stroke(r.path);
          }
          const stroke = highlight || ranked ? 1 : taste ? 0.17 + 0.36 * strength : 0.67;
          ctx.globalAlpha = muted ? stroke * (ranked ? 0.5 : 0.27) : stroke;
          ctx.lineWidth = (highlight ? 3.5 : ranked ? 2.8 : taste ? 1.1 : 1.35) / scale;
          ctx.stroke(r.path);
        }
        ctx.restore();
      }
      // Batch personal points by color, evidence and focus. Draw warm dots last.
      const buckets: XY[][] = Array.from({ length: taste ? heat.length * bucketsPerColor : groups.length }, () => []);
      const dots: number[][] = buckets.map(() => []);
      visible = [];
      labels = [];
      const size = clamp(Math.min(w, h) / 590, 0.65, 1.12) * zoom ** 0.28;
      for (const id of ids) {
        const [x, y] = screen(id);
        if (x < 0 || y < 0 || x > w || y > h) continue;
        const g = points[id]![2];
        visible.push(id);
        const stat = taste?.tags[id];
        const bucket = stat ? stat.band * bucketsPerColor + (stat.n < 3 ? 0 : stat.n < 8 ? 2 : 4)
          + Number(highlighted.has(g) || (!dim && !!taste?.ranks[g])) : g;
        buckets[bucket].push([x, y]);
        dots[bucket].push(id);
      }
      buckets.forEach((coords, g) => {
        if (!coords.length) return;
        const focused = taste ? g % 2 === 1 : highlighted.has(g);
        const band = Math.floor(g / bucketsPerColor);
        const opacity = taste ? (band ? evidenceOpacity[Math.floor((g % bucketsPerColor) / 2)] : 0.29) : 1;
        ctx.globalAlpha = opacity * (focused ? 1 : dim ? 0.28 : taste && zoom < 2 ? 0.74 : 0.86);
        ctx.beginPath();
        coords.forEach(([x, y], i) => {
          const id = dots[g][i];
          const r = (taste ? taste.tags[id].radius : radii[id]) * size * (points[id]![2] === hot ? 1.2 : 1);
          ctx.moveTo(x + r, y);
          ctx.arc(x, y, r, 0, tau);
        });
        ctx.fillStyle = taste ? heat[band] : palette[g];
        ctx.fill();
      });
      ctx.globalAlpha = 1;
      if (current.current.sharedTags?.length) {
        ctx.strokeStyle = css.getPropertyValue('--color-primary').trim();
        ctx.lineWidth = 1.8;
        ctx.beginPath();
        for (const id of current.current.sharedTags) {
          const [x, y] = screen(id);
          const r = (taste?.tags[id].radius ?? radii[id]) * size + 3;
          ctx.moveTo(x + r, y);
          ctx.arc(x, y, r, 0, tau);
        }
        ctx.stroke();
      }
      const relatedGroups = groups[group]?.similar ?? [];
      const marker = active === undefined ? null : screen(active);
      if (marker && active !== undefined) {
        if (lines && zoom < 3) {
          ctx.setLineDash([4, 4]);
          for (const [g] of relatedGroups) {
            const pos = screen(anchors[g]);
            ctx.globalAlpha = g === preview ? 1 : 0.62;
            link(screen(anchors[group]), pos, fg, g === preview ? 2.4 : 1.1);
            ctx.setLineDash([]);
            circle(...pos, 4, ink(anchors[g]), fg, 1.3);
            ctx.setLineDash([4, 4]);
          }
          ctx.globalAlpha = 1;
          ctx.setLineDash([]);
        } else if (lines) {
          for (const id of related) {
            const target = screen(id);
            ctx.globalAlpha = 0.75;
            link(marker, target, fg, 1.2);
            ctx.globalAlpha = 1;
            circle(...target, 4, ink(id), fg, 1.5);
          }
        }
        circle(...marker, 11, bg, fg, 1.5);
        circle(...marker, 6, ink(active));
      }
      for (const id of chosenTags) {
        if (id === active) continue;
        const [x, y] = screen(id);
        circle(x, y, 9, bg, fg, 1.5);
        circle(x, y, 5, ink(id));
      }
      if (hover >= 0) circle(...screen(hover), 5, ink(hover), fg, 1.5);
      if (!names) return;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      const rankedAnchors = taste?.highlights.map(({ id }) => screen(anchors[id])) ?? [];
      function label(id: number, text: string, kind: 'active' | 'group' | 'tag') {
        const [x, y] = screen(id);
        const important = kind === 'active';
        const isGroup = kind === 'group';
        const g = points[id]![2];
        const rank = isGroup ? taste?.ranks[g] : 0;
        const focused = isGroup && highlighted.has(g);
        if (x < 0 || x > w || y < 0 || y > h) return;
        const compact = rank && w < 460;
        ctx.font = (compact ? '700 12' : important || rank || focused ? '700 14' : isGroup ? '650 13' : '500 12') + 'px system-ui, sans-serif';
        const width = Math.min(w - 14, ctx.measureText(text).width + (rank ? 36 : isGroup ? 24 : 16));
        const height = compact ? 24 : rank ? 27 : important ? 26 : 23;
        const centered = x - width / 2;
        const offsets = rank
          ? [y - height - 20, y + 20, y + 10, y - height - 10, y - height - 32, y + 32]
          : [y < 48 ? y + 14 : y - height - (important ? 16 : 8)];
        const fits = (left: number, top: number) => {
          if (top < 4 || top + height > h - 4 || (top + height > h - 53 && (taste || left + width > w - 185))) return false;
          if (top < 56 && left < 220) return false;
          if (!important && zoom < 5 && rankedAnchors.some(([u, v]) =>
            left < u + 9 && left + width > u - 9 && top < v + 9 && top + height > v - 9,
          )) return false;
          if (!important && marker) {
            const [sx, sy] = marker;
            if (left < sx + 15 && left + width > sx - 15 && top < sy + 15 && top + height > sy - 15) return false;
          }
          return !labels.some(
            ([u, v, a, b]) =>
              left < u + a + 7 && left + width + 7 > u && top < v + b + 5 && top + height + 5 > v,
          );
        };
        // On narrow screens, nudge a badge sideways before hiding a nearby group.
        const shift = rank ? Math.max(0, width / 2 - 10) : 0;
        let left = clamp(centered, 5, w - width - 5);
        let top = offsets.find(y => fits(left, y));
        if (top === undefined && shift) {
          for (const dx of [-shift, shift]) {
            left = clamp(centered + dx, 5, w - width - 5);
            top = offsets.find(y => fits(left, y));
            if (top !== undefined) break;
          }
        }
        if (top === undefined) return;
        labels.push([left, top, width, height, id, isGroup]);
        const tint = rank ? heat[4] : palette[g];
        if (rank) {
          const end: XY = [clamp(x, left + 8, left + width - 8), top > y ? top : top + height];
          link([x, y], end, bg, 4);
          link([x, y], end, tint, 2);
          circle(x, y, 3, tint, bg, 1);
        }
        const subdued = isGroup && taste && !rank && !focused;
        ctx.globalAlpha = subdued ? 0.78 : 1;
        ctx.beginPath();
        ctx.roundRect(left, top, width, height, 6);
        ctx.fillStyle = important ? fg : rank || focused ? tint : bg;
        ctx.fill();
        if (isGroup) {
          ctx.strokeStyle = chosenGroups.has(g) ? color('primary') : rank || focused ? bg : subdued ? heat[0] : tint;
          ctx.lineWidth = rank || focused ? 2 : 1;
          ctx.stroke();
          if (rank) {
            circle(left + 14, top + height / 2, 9, bg);
            ctx.fillStyle = tint;
            ctx.fillText(String(rank), left + 14, top + height / 2, 14);
          } else {
            circle(left + 9, top + height / 2, 3, focused ? bg : subdued ? heat[0] : tint);
          }
        }
        ctx.fillStyle = important || rank || focused ? bg : fg;
        ctx.fillText(text, left + width / 2 + (rank ? 9 : isGroup ? 5 : 0), top + height / 2, width - (rank ? 31 : 10));
        ctx.globalAlpha = 1;
      }
      if (active !== undefined) label(active, points[active]![0], 'active');
      for (const id of chosenTags) {
        if (id !== active) label(id, points[id]![0], 'active');
      }
      if (zoom < 5) {
        const order = taste ? [...taste.order] :
          [...relatedGroups.map((p) => p[0]), ...islands.map((r) => r.group)];
        if (group >= 0) order.unshift(group);
        for (const g of chosenGroups) order.unshift(g);
        if (preview >= 0) order.unshift(preview);
        const used: XY[] = [];
        for (const g of new Set(order)) {
          const ranked = taste?.ranks[g];
          const text = taste && ranked ? taste.highlights[ranked - 1].name :
            groups[g].short || (chosenGroups.has(g) ? groups[g].name || points[anchors[g]]![0] : null);
          const [x, y] = screen(anchors[g]);
          if (
            !text || (taste && !taste.groups[g] && !highlighted.has(g)) ||
            (active !== undefined && text === points[active]![0]) ||
            (!ranked && used.some(([a, b]) => Math.hypot(x - a, y - b) < (zoom < 2 ? 88 : 66)))
          )
            continue;
          const before = labels.length;
          label(anchors[g], text, 'group');
          if (before !== labels.length) used.push([x, y]);
        }
      }
      if (zoom >= 2) {
        const taken: XY[] = [];
        // The personal list already has one entry per matched tag.
        const candidates = taste
          ? taste.priority.concat(related.filter((id) => !taste.tags[id].n))
          : new Set([...related, ...visible]);
        for (const id of candidates) {
          if (id === active || chosenTags.has(id)) continue;
          const [x, y] = screen(id);
          if (x < 0 || y < 0 || x > w || y > h) continue;
          if (taken.some(([a, b]) => Math.hypot(x - a, y - b) < (zoom >= 5 ? 42 : 86))) continue;
          const before = labels.length,
            p = points[id]!;
          const n = taste ? taste.tags[id].n : p[1];
          label(id, p[0] + (zoom >= 10 ? ' · ' + n.toLocaleString() : ''), 'tag');
          if (before !== labels.length) taken.push([x, y]);
          if (taken.length > 95) break;
        }
      }
    }
    const position = (e: MouseEvent): XY => {
      const rect = surface.getBoundingClientRect();
      return [e.clientX - rect.left, e.clientY - rect.top];
    };
    function pick(x: number, y: number) {
      for (const [a, b, c, d, id, isGroup] of labels) {
        if (x >= a && y >= b && x <= a + c && y <= b + d) return { id, isGroup };
      }
      let best = 81,
        found = -1;
      for (const id of visible) {
        const [u, v] = screen(id);
        const dist = (u - x) ** 2 + (v - y) ** 2;
        if (dist < best) {
          found = id;
          best = dist;
        }
      }
      if (found >= 0) return { id: found, isGroup: false };
      if (!current.current.outlines) return;
      ctx.save();
      ctx.resetTransform();
      const shape = islands.find((r) =>
        ctx.isPointInPath(r.path, cx + (x - w / 2) / scale, cy + (y - h / 2) / scale),
      );
      ctx.restore();
      if (shape) return { id: shape.tag, isGroup: true };
    }
    function reset() {
      zoom = 1;
      cx = cy = 0;
      clear();
      request();
    }
    function center(id: number, level: number) {
      const p = points[id]!;
      zoom = level;
      cx = p[3];
      cy = p[4];
      clear();
      request();
    }
    function focus() {
      const { active } = current.current;
      if (active !== undefined) center(active, 10);
    }
    // At 4× both the group's badge and its individual tag labels are visible.
    function focusGroup(id: number) {
      center(anchors[id], 4);
    }
    function zoomAt(factor: number, x = w / 2, y = h / 2) {
      const next = clamp(zoom * factor, 1, 64);
      if (next === 1) {
        reset();
        return;
      }
      cx += ((x - w / 2) / scale) * (1 - zoom / next);
      cy += ((y - h / 2) / scale) * (1 - zoom / next);
      scale *= next / zoom;
      zoom = next;
      clear();
      request();
    }
    function pan(dx: number, dy: number) {
      cx = clamp(cx - dx / scale, -10000, 10000);
      cy = clamp(cy - dy / scale, -10000, 10000);
      clear();
      request();
    }
    const fingers = new Map<number, XY>();
    let moved = false,
      origin: XY = [0, 0];
    const span = () => {
      const [a, b] = [...fingers.values()];
      return Math.max(1, Math.hypot(a[0] - b[0], a[1] - b[1]));
    };
    surface.onpointerdown = (e) => {
      if (e.button !== 0) return;
      clear();
      surface.setPointerCapture(e.pointerId);
      origin = position(e);
      fingers.set(e.pointerId, origin);
      moved = fingers.size > 1;
    };
    surface.onpointermove = (e) => {
      const [x, y] = position(e);
      const last = fingers.get(e.pointerId);
      if (last) {
        if (fingers.size === 2) {
          const old = span();
          fingers.set(e.pointerId, [x, y]);
          const [a, b] = [...fingers.values()];
          zoomAt(span() / old, (a[0] + b[0]) / 2, (a[1] + b[1]) / 2);
          moved = true;
          return;
        }
        if (Math.hypot(x - origin[0], y - origin[1]) > 4) moved = true;
        if (moved) {
          pan(x - last[0], y - last[1]);
          surface.style.cursor = 'grabbing';
        }
        fingers.set(e.pointerId, [x, y]);
        return;
      }
      if (e.pointerType === 'touch') return;
      const id = pick(x, y)?.id ?? -1;
      if (id !== hover) {
        hover = id;
        request();
      }
      if (id < 0) {
        clear();
        return;
      }
      surface.style.cursor = 'pointer';
      const p = points[id]!,
        g = groups[p[2]];
      tip.hidden = false;
      tip.textContent = p[0] + ' · ' + p[1].toLocaleString() + '\n' + (g.name || g.examples);
      const stat = current.current.taste?.tags[id];
      if (stat) tip.textContent += '\n' + translator.current(current.current.taste?.artist ? 'artistMap.works' : 'tagMap.savedCount', { n: stat.n })
        + ' · ' + translator.current('tagMap.lift') + ' ' + stat.lift.toFixed(2) + '×';
      tip.style.left = clamp(x + 14, 4, w - tip.offsetWidth - 4) + 'px';
      tip.style.top = (y > tip.offsetHeight + 14 ? y - tip.offsetHeight - 10 : y + 16) + 'px';
    };
    surface.onpointerup = (e) => {
      if (!fingers.delete(e.pointerId)) return;
      clear();
      request();
      if (!moved) {
        const target = pick(...position(e));
        if (!target) return;
        if (target.isGroup && current.current.selection) current.current.onGroup(points[target.id]![2]);
        else if (!current.current.selection && target.id === current.current.active) focus();
        else current.current.onPick(target.id);
      }
    };
    surface.onpointercancel = (e) => {
      fingers.delete(e.pointerId);
      moved = true;
      clear();
      request();
    };
    surface.onpointerleave = () => {
      clear();
      request();
    };
    const wheel = (e: WheelEvent) => {
      if (!e.ctrlKey && zoom <= 1 && e.deltaY > 0) return;
      e.preventDefault();
      zoomAt(Math.exp(-clamp(e.deltaY * (e.ctrlKey ? 0.012 : 0.003), -0.5, 0.5)), ...position(e));
    };
    surface.addEventListener('wheel', wheel, { passive: false });
    surface.onkeydown = (e) => {
      const keys: Record<string, () => void> = {
        '+': () => zoomAt(1.6),
        '=': () => zoomAt(1.6),
        '-': () => zoomAt(0.625),
        '0': reset,
        ArrowLeft: () => pan(50, 0),
        ArrowRight: () => pan(-50, 0),
        ArrowUp: () => pan(0, 50),
        ArrowDown: () => pan(0, -50),
      };
      if (Object.hasOwn(keys, e.key)) {
        e.preventDefault();
        keys[e.key]();
      }
    };
    tools.current = { draw: request, zoom: zoomAt, reset, focus, focusGroup };
    const resize = new ResizeObserver(request);
    resize.observe(surface);
    const theme = new MutationObserver(request);
    theme.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme', 'style'] });
    request();
    return () => {
      resize.disconnect();
      theme.disconnect();
      cancelAnimationFrame(frame);
      surface.removeEventListener('wheel', wheel);
      surface.onpointerup =
        surface.onpointerdown =
        surface.onpointermove =
        surface.onpointercancel =
        surface.onpointerleave =
          null;
      surface.onkeydown = null;
      tools.current = null;
    };
  }, [atlas]);

  return (
    <>
      <canvas className={styles.canvas} ref={canvas} tabIndex={0} aria-label={t('tagMap.canvas')} />
      <div hidden className={styles.tip} ref={hint} />
      <div className={styles.zoom}>
        <button
          disabled={props.active === undefined}
          title={t('tagMap.focus')}
          aria-label={t('tagMap.focus')}
          onClick={() => tools.current?.focus()}
        >
          <Focus size={17} />
        </button>
        <button
          disabled={percent <= 100}
          aria-label={t('tagMap.minus')}
          onClick={() => tools.current?.zoom(0.625)}
        >
          <Minus size={16} />
        </button>
        <span>{percent}%</span>
        <button
          disabled={percent >= 6400}
          aria-label={t('tagMap.plus')}
          onClick={() => tools.current?.zoom(1.6)}
        >
          <Plus size={16} />
        </button>
        <button title={t('tagMap.reset')} aria-label={t('tagMap.reset')} onClick={() => tools.current?.reset()}>
          <Scan size={17} />
        </button>
      </div>
    </>
  );
}
