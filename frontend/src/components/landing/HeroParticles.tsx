import { useEffect, useRef } from "react";

import { useTheme } from "../../providers/ThemeProvider";

interface Star {
  nx: number;
  ny: number;
  phaseX: number;
  phaseY: number;
  drift: number;
  speed: number;
  alpha: number;
  breathPhase: number;
  breathSpeed: number;
  radius: number;
  colorIndex: number;
  offsetX: number;
  offsetY: number;
}

function createStars(count: number): Star[] {
  return Array.from({ length: count }, () => ({
    nx: Math.random() ** 0.75,
    ny: Math.random(),
    phaseX: Math.random() * Math.PI * 2,
    phaseY: Math.random() * Math.PI * 2,
    drift: 12 + Math.random() * 24,
    speed: 0.34 + Math.random() * 0.4,
    alpha: 0.4 + Math.random() * 0.35,
    breathPhase: Math.random() * Math.PI * 2,
    breathSpeed: 0.4 + Math.random() * 0.5,
    radius: 0.8 + Math.random() ** 4 * 3.2,
    colorIndex: Math.floor(Math.random() * 3),
    offsetX: 0,
    offsetY: 0,
  }));
}

/** Alpha multiplier: stars nearly vanish inside the copy area, fading softly at its edge. */
function textFade(x: number, y: number, width: number, height: number): number {
  const left = 0;
  const right = width * 0.56;
  const top = height * 0.1;
  const bottom = height * 0.9;
  const dx = Math.max(left - x, 0, x - right);
  const dy = Math.max(top - y, 0, y - bottom);
  const distance = Math.hypot(dx, dy);
  const floor = 0.55;
  if (distance <= 0) {
    return floor;
  }
  const t = Math.min(1, distance / 72);
  return floor + (1 - floor) * t * t * (3 - 2 * t);
}

function readPalette(dark: boolean): string[] {
  const style = getComputedStyle(document.documentElement);
  const read = (token: string) => style.getPropertyValue(token).trim();
  return dark
    ? [read("--color-accent"), read("--color-success"), read("--color-info")]
    : [read("--color-accent"), read("--color-accent-hover"), read("--color-info")];
}

/** Slow drifting, breathing stars behind the hero copy. Theme-aware, offscreen-paused. */
export function HeroParticles() {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const { resolved } = useTheme();
  const paletteRef = useRef(readPalette(resolved === "dark"));
  const alphaBoostRef = useRef(resolved === "dark" ? 1 : 2.2);
  const redrawStaticRef = useRef<() => void>(() => undefined);

  useEffect(() => {
    paletteRef.current = readPalette(resolved === "dark");
    alphaBoostRef.current = resolved === "dark" ? 1 : 2.2;
    redrawStaticRef.current();
  }, [resolved]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) {
      return;
    }
    const ctx = canvas.getContext("2d");
    if (!ctx) {
      return;
    }

    const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const stars = createStars(window.innerWidth < 768 ? 150 : 260);
    let width = 0;
    let height = 0;
    let frame = 0;
    let last = 0;
    let elapsed = 0;
    let visible = true;
    const pointer = { x: -1000, y: -1000, active: false };
    const HOVER_RADIUS = 130;

    const draw = () => {
      if (!width || !height) {
        return;
      }
      ctx.clearRect(0, 0, width, height);
      for (const star of stars) {
        const color = paletteRef.current[star.colorIndex];
        if (!color) {
          continue;
        }
        ctx.fillStyle = color;
        const baseX = star.nx * width + Math.sin(elapsed * star.speed + star.phaseX) * star.drift;
        const baseY = star.ny * height + Math.cos(elapsed * star.speed * 0.72 + star.phaseY) * star.drift;

        let targetX = 0;
        let targetY = 0;
        if (pointer.active) {
          const dx = baseX - pointer.x;
          const dy = baseY - pointer.y;
          const distance = Math.hypot(dx, dy);
          if (distance > 0 && distance < HOVER_RADIUS) {
            const strength = (1 - distance / HOVER_RADIUS) ** 2 * 46;
            targetX = (dx / distance) * strength;
            targetY = (dy / distance) * strength;
          }
        }
        star.offsetX += (targetX - star.offsetX) * 0.12;
        star.offsetY += (targetY - star.offsetY) * 0.12;

        const x = baseX + star.offsetX;
        const y = baseY + star.offsetY;
        const breath = 0.68 + 0.32 * Math.sin(elapsed * star.breathSpeed + star.breathPhase);
        const alpha = Math.min(1, star.alpha * breath * textFade(x, y, width, height) * alphaBoostRef.current);
        if (alpha < 0.01) {
          continue;
        }
        ctx.globalAlpha = alpha;
        ctx.beginPath();
        ctx.arc(x, y, star.radius, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.globalAlpha = 1;
    };

    const loop = (now: number) => {
      const delta = last ? Math.min((now - last) / 1000, 0.05) : 0.016;
      last = now;
      elapsed += delta;
      draw();
      frame = requestAnimationFrame(loop);
    };

    const start = () => {
      if (!reduceMotion && visible && !frame) {
        frame = requestAnimationFrame(loop);
      }
    };
    const stop = () => {
      if (frame) {
        cancelAnimationFrame(frame);
        frame = 0;
      }
    };

    const resize = () => {
      const rect = canvas.getBoundingClientRect();
      const ratio = Math.min(window.devicePixelRatio || 1, 2);
      width = rect.width;
      height = rect.height;
      canvas.width = Math.round(width * ratio);
      canvas.height = Math.round(height * ratio);
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
      if (reduceMotion) {
        draw();
      }
    };

    redrawStaticRef.current = () => {
      if (reduceMotion) {
        draw();
      }
    };

    const host = canvas.parentElement;
    const handleMove = (event: MouseEvent) => {
      if (!host) {
        return;
      }
      const rect = host.getBoundingClientRect();
      pointer.x = event.clientX - rect.left;
      pointer.y = event.clientY - rect.top;
      pointer.active = true;
    };
    const handleLeave = () => {
      pointer.active = false;
    };
    host?.addEventListener("mousemove", handleMove);
    host?.addEventListener("mouseleave", handleLeave);

    const resizeObserver = new ResizeObserver(resize);
    resizeObserver.observe(canvas);
    resize();

    const intersectionObserver =
      typeof IntersectionObserver === "undefined"
        ? null
        : new IntersectionObserver(
            (entries) => {
              visible = entries.some((entry) => entry.isIntersecting);
              if (visible) {
                start();
              } else {
                stop();
              }
            },
            { threshold: 0.01 },
          );
    intersectionObserver?.observe(canvas);

    if (reduceMotion) {
      draw();
    } else {
      start();
    }

    return () => {
      stop();
      host?.removeEventListener("mousemove", handleMove);
      host?.removeEventListener("mouseleave", handleLeave);
      resizeObserver.disconnect();
      intersectionObserver?.disconnect();
    };
  }, []);

  return (
    <canvas
      ref={canvasRef}
      aria-hidden="true"
      className="pointer-events-none absolute inset-0 z-0 h-full w-full"
    />
  );
}
