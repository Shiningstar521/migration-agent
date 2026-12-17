import { useEffect, useRef } from "react";

import { useTheme } from "../../providers/ThemeProvider";

interface Stream {
  startY: number;
  phase: number;
  speed: number;
  dots: number;
  colorIndex: number;
}

function createStreams(count: number): Stream[] {
  return Array.from({ length: count }, (_, i) => ({
    startY: (i + 0.5) / count,
    phase: Math.random(),
    speed: 0.06 + Math.random() * 0.05,
    dots: 13 + Math.floor(Math.random() * 9),
    colorIndex: Math.random() < 0.78 ? 0 : 1,
  }));
}

function readPalette(): string[] {
  const style = getComputedStyle(document.documentElement);
  const read = (token: string) => style.getPropertyValue(token).trim();
  return [read("--color-info"), read("--color-accent")];
}

/** Converging particle streams: dots fan out on the left and collapse into one point. */
export function CTAParticles() {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const { resolved } = useTheme();
  const paletteRef = useRef(readPalette());
  const alphaBoostRef = useRef(resolved === "dark" ? 1 : 2.4);
  const darkRef = useRef(resolved === "dark");
  const redrawRef = useRef<() => void>(() => undefined);

  useEffect(() => {
    paletteRef.current = readPalette();
    alphaBoostRef.current = resolved === "dark" ? 1 : 2.4;
    darkRef.current = resolved === "dark";
    redrawRef.current();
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
    const streams = createStreams(20);
    let width = 0;
    let height = 0;
    let frame = 0;
    let last = 0;
    let elapsed = 0;
    let visible = true;

    const draw = () => {
      if (!width || !height) {
        return;
      }
      ctx.clearRect(0, 0, width, height);
      const palette = paletteRef.current;
      if (!palette[0] || !palette[1]) {
        return;
      }
      const convergeX = width * 0.6;
      const centerY = height * 0.5;

      const boost = alphaBoostRef.current;

      for (const stream of streams) {
        const y0 = stream.startY * height;
        ctx.fillStyle = palette[stream.colorIndex];
        for (let k = 0; k < stream.dots; k += 1) {
          const t = (k / stream.dots + stream.phase + elapsed * stream.speed) % 1;
          const ease = t * t * (3 - 2 * t);
          const x = t * convergeX;
          const y = y0 + (centerY - y0) * ease;
          const fadeIn = Math.min(1, t / 0.08);
          const fadeOut = Math.min(1, (1 - t) / 0.18);
          const alpha = Math.min(1, (0.2 + 0.5 * t) * fadeIn * fadeOut * boost);
          ctx.globalAlpha = alpha;
          const radius = 0.8 + 1.1 * t;
          ctx.beginPath();
          ctx.arc(x, y, radius, 0, Math.PI * 2);
          ctx.fill();
        }
      }

      if (darkRef.current) {
        const glow = ctx.createRadialGradient(convergeX, centerY, 0, convergeX, centerY, 16);
        glow.addColorStop(0, palette[0]);
        glow.addColorStop(1, "transparent");
        ctx.globalAlpha = 0.6;
        ctx.fillStyle = glow;
        ctx.beginPath();
        ctx.arc(convergeX, centerY, 16, 0, Math.PI * 2);
        ctx.fill();
      } else {
        ctx.globalAlpha = 0.9;
        ctx.fillStyle = palette[0];
        ctx.beginPath();
        ctx.arc(convergeX, centerY, 2.5, 0, Math.PI * 2);
        ctx.fill();
      }

      const gradient = ctx.createLinearGradient(convergeX, 0, width, 0);
      gradient.addColorStop(0, palette[0]);
      gradient.addColorStop(1, "transparent");
      ctx.globalAlpha = Math.min(1, 0.85 * boost);
      ctx.strokeStyle = gradient;
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      ctx.moveTo(convergeX, centerY);
      ctx.lineTo(width, centerY);
      ctx.stroke();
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

    redrawRef.current = () => {
      if (reduceMotion) {
        draw();
      }
    };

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
      resizeObserver.disconnect();
      intersectionObserver?.disconnect();
    };
  }, []);

  return (
    <canvas
      ref={canvasRef}
      aria-hidden="true"
      className="h-full w-full"
    />
  );
}
