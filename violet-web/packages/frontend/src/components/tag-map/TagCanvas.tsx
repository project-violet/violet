import { useLayoutEffect, useRef, useState } from 'react';
import { Focus, Minus, Plus, Scan } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import type { TagAtlas } from '@violet-web/shared';
import styles from '../../pages/TagMapPage.module.css';

type XY = [number, number];
interface Props {
  atlas: TagAtlas;
  active: number;
  related: number[];
  preview: number;
  outlines: boolean;
  names: boolean;
  lines: boolean;
  onPick: (id: number) => void;
}
type Tools = { draw: () => void; zoom: (factor: number) => void; reset: () => void; focus: () => void };
const clamp = (x: number, min: number, max: number) => Math.max(min, Math.min(x, max));
const tau = Math.PI * 2;

export function TagCanvas(props: Props) {
  const { t } = useTranslation();
  const canvas = useRef<HTMLCanvasElement>(null);
  const hint = useRef<HTMLDivElement>(null);
  const tools = useRef<Tools | null>(null);
  const current = useRef(props);
  const [percent, setPercent] = useState(100);
  const { atlas } = props;
  useLayoutEffect(() => {
    current.current = props;
    tools.current?.draw();
  }, [props]);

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
    let labels: [number, number, number, number, number][] = [];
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
      const { active, preview, related, names, outlines, lines } = current.current;
      if (selected !== active) {
        selected = active;
        clear();
        if (zoom > 1) {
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
      const group = points[active]![2];
      const hot = preview >= 0 ? preview : hover >= 0 ? points[hover]![2] : group;
      const dim = hover >= 0 || preview >= 0;
      if (outlines) {
        ctx.save();
        ctx.translate(w / 2 - cx * scale, h / 2 - cy * scale);
        ctx.scale(scale, scale);
        for (const r of islands) {
          const highlight = hot === r.group || group === r.group;
          ctx.fillStyle = ctx.strokeStyle = palette[r.group];
          ctx.globalAlpha = highlight ? 0.25 : dim ? 0.045 : 0.13;
          ctx.fill(r.path);
          ctx.globalAlpha = highlight ? 1 : dim ? 0.18 : 0.55;
          ctx.lineWidth = (highlight ? 2 : 1) / scale;
          ctx.stroke(r.path);
        }
        ctx.restore();
      }
      const buckets: XY[][] = groups.map(() => []);
      const dots: number[][] = groups.map(() => []);
      visible = [];
      labels = [];
      const size = clamp(Math.min(w, h) / 590, 0.65, 1.12) * zoom ** 0.28;
      for (const id of ids) {
        const [x, y] = screen(id);
        if (x < 0 || y < 0 || x > w || y > h) continue;
        const g = points[id]![2];
        visible.push(id);
        buckets[g].push([x, y]);
        dots[g].push(id);
      }
      buckets.forEach((coords, g) => {
        if (!coords.length) return;
        ctx.globalAlpha = hot === g || g === group ? 1 : dim ? 0.28 : 0.86;
        ctx.beginPath();
        coords.forEach(([x, y], i) => {
          const r = radii[dots[g][i]] * size * (g === hot ? 1.2 : 1);
          ctx.moveTo(x + r, y);
          ctx.arc(x, y, r, 0, tau);
        });
        ctx.fillStyle = palette[g];
        ctx.fill();
      });
      ctx.globalAlpha = 1;
      const [sx, sy] = screen(active);
      const relatedGroups = groups[group].similar;
      if (lines && zoom < 3) {
        ctx.setLineDash([4, 4]);
        for (const [g] of relatedGroups) {
          const pos = screen(anchors[g]);
          ctx.globalAlpha = g === preview ? 1 : 0.62;
          link(screen(anchors[group]), pos, fg, g === preview ? 2.4 : 1.1);
          ctx.setLineDash([]);
          circle(...pos, 4, palette[g], fg, 1.3);
          ctx.setLineDash([4, 4]);
        }
        ctx.globalAlpha = 1;
        ctx.setLineDash([]);
      } else if (lines) {
        for (const id of related) {
          const target = screen(id);
          ctx.globalAlpha = 0.75;
          link([sx, sy], target, fg, 1.2);
          ctx.globalAlpha = 1;
          circle(...target, 4, palette[points[id]![2]], fg, 1.5);
        }
      }
      circle(sx, sy, 11, bg, fg, 1.5);
      circle(sx, sy, 6, palette[group]);
      if (hover >= 0) circle(...screen(hover), 5, palette[points[hover]![2]], fg, 1.5);
      if (!names) return;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      function label(id: number, text: string, kind: 'active' | 'group' | 'tag') {
        const [x, y] = screen(id);
        const important = kind === 'active';
        const isGroup = kind === 'group';
        if (x < 0 || x > w || y < 0 || y > h) return;
        ctx.font = (important ? '700 14' : isGroup ? '650 13' : '500 12') + 'px system-ui, sans-serif';
        const width = Math.min(w - 14, ctx.measureText(text).width + (isGroup ? 24 : 16));
        const height = important ? 26 : 23;
        const left = clamp(x - width / 2, 5, w - width - 5);
        const top = y < 48 ? y + 14 : y - height - (important ? 16 : 8);
        if (top + height > h - 4 || (top + height > h - 53 && left + width > w - 185)) return;
        if (top < 56 && left < 220) return;
        if (!important && left < sx + 15 && left + width > sx - 15 && top < sy + 15 && top + height > sy - 15)
          return;
        if (
          labels.some(
            ([u, v, a, b]) =>
              left < u + a + 7 && left + width + 7 > u && top < v + b + 5 && top + height + 5 > v,
          )
        )
          return;
        labels.push([left, top, width, height, id]);
        ctx.globalAlpha = important ? 1 : 0.94;
        ctx.beginPath();
        ctx.roundRect(left, top, width, height, 6);
        ctx.fillStyle = important ? fg : bg;
        ctx.fill();
        ctx.globalAlpha = 1;
        if (isGroup) {
          const tint = palette[points[id]![2]];
          ctx.strokeStyle = tint;
          ctx.lineWidth = 1;
          ctx.stroke();
          circle(left + 9, top + height / 2, 3, tint);
        }
        ctx.fillStyle = important ? bg : fg;
        ctx.fillText(text, left + width / 2 + (isGroup ? 5 : 0), top + height / 2, width - 10);
      }
      label(active, points[active]![0], 'active');
      if (zoom < 5) {
        const order = [group, ...relatedGroups.map((p) => p[0]), ...islands.map((r) => r.group)];
        if (preview >= 0) order.unshift(preview);
        const used: XY[] = [];
        for (const g of new Set(order)) {
          const text = groups[g].short;
          const [x, y] = screen(anchors[g]);
          if (
            !text ||
            text === points[active]![0] ||
            used.some(([a, b]) => Math.hypot(x - a, y - b) < (zoom < 2 ? 88 : 66))
          )
            continue;
          const before = labels.length;
          label(anchors[g], text, 'group');
          if (before !== labels.length) used.push([x, y]);
        }
      }
      if (zoom >= 2) {
        const taken: XY[] = [];
        for (const id of new Set([...related, ...visible])) {
          if (id === active) continue;
          const [x, y] = screen(id);
          if (taken.some(([a, b]) => Math.hypot(x - a, y - b) < (zoom >= 5 ? 42 : 86))) continue;
          const before = labels.length,
            p = points[id]!;
          label(id, p[0] + (zoom >= 10 ? ' · ' + p[1].toLocaleString() : ''), 'tag');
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
      for (const [a, b, c, d, id] of labels) if (x >= a && y >= b && x <= a + c && y <= b + d) return id;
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
      if (found >= 0 || !current.current.outlines) return found;
      ctx.save();
      ctx.resetTransform();
      const shape = islands.find((r) =>
        ctx.isPointInPath(r.path, cx + (x - w / 2) / scale, cy + (y - h / 2) / scale),
      );
      ctx.restore();
      return shape?.tag ?? -1;
    }
    function reset() {
      zoom = 1;
      cx = cy = 0;
      clear();
      request();
    }
    function focus() {
      const p = points[current.current.active]!;
      zoom = 10;
      cx = p[3];
      cy = p[4];
      clear();
      request();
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
      const id = pick(x, y);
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
      tip.style.left = clamp(x + 14, 4, w - tip.offsetWidth - 4) + 'px';
      tip.style.top = (y > tip.offsetHeight + 14 ? y - tip.offsetHeight - 10 : y + 16) + 'px';
    };
    surface.onpointerup = (e) => {
      if (!fingers.delete(e.pointerId)) return;
      clear();
      request();
      if (!moved) {
        const id = pick(...position(e));
        if (id === current.current.active) focus();
        else if (id >= 0) current.current.onPick(id);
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
    tools.current = { draw: request, zoom: zoomAt, reset, focus };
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
        <button title={t('tagMap.focus')} aria-label={t('tagMap.focus')} onClick={() => tools.current?.focus()}>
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
