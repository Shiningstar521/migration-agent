import { useState } from "react";
import { useNavigate } from "react-router";
import { ArrowRight, KeyRound, Sparkles } from "lucide-react";

import { AccessTokenDialog } from "../components/layout/AccessTokenDialog";
import { Logo } from "../components/layout/Logo";
import { ThemeMenu } from "../components/layout/ThemeMenu";
import {
  CTASection,
  FeatureBento,
  HeroParticles,
  LifecycleShowcase,
  Reveal,
  ScenariosTech,
  TrustBar,
} from "../components/landing";
import { Badge, Button } from "../components/ui";
import { useAccessToken } from "../lib/token";

export function LandingPage() {
  const navigate = useNavigate();
  const [tokenOpen, setTokenOpen] = useState(false);
  const { configured } = useAccessToken();

  return (
    <div className="h-screen overflow-y-auto bg-bg">
      <header className="sticky top-0 z-40 flex w-full items-center justify-between gap-3 border-b border-transparent bg-bg/90 px-8 py-5 backdrop-blur-sm">
        <Logo />
        <div className="flex items-center gap-2">
          <Button
            variant="ghost"
            size="sm"
            icon={<KeyRound size={14} />}
            onClick={() => setTokenOpen(true)}
          >
            访问令牌 · {configured ? "已配置" : "未配置"}
          </Button>
          <Button variant="primary" size="sm" onClick={() => navigate("/app")}>
            进入工作台
          </Button>
          <ThemeMenu />
        </div>
      </header>

      <section className="relative w-full overflow-hidden px-8 pb-40 pt-24 lg:pt-32">
        <HeroParticles />
        <div className="relative z-10 max-w-2xl md:pl-20">
          <Badge tone="accent" className="mb-5 px-2.5 py-1 text-xs">
            <Sparkles size={12} /> Pydantic V1 → V2 迁移工作台
          </Badge>
          <h1 className="text-[40px] font-semibold leading-[1.15] tracking-tight text-ink sm:text-[52px]">
            把依赖升级交给
            <br />
            可审计的迁移 Agent
          </h1>
          <p className="mt-5 max-w-xl text-[15px] leading-7 text-ink2">
            面向 Python 仓库的可审计依赖升级：只读分析、隔离执行、独立验收，每一步都有据可查。
          </p>
          <div className="mt-8 flex flex-wrap items-center gap-3">
            <Button
              variant="primary"
              icon={<ArrowRight size={16} />}
              className="h-11 px-9"
              onClick={() => navigate("/app")}
            >
              开始体验
            </Button>
            <Button
              variant="secondary"
              className="h-11 px-9"
              onClick={() => document.getElementById("flow")?.scrollIntoView({ behavior: "smooth" })}
            >
              查看工作流程
            </Button>
          </div>
        </div>
      </section>

      <TrustBar />

      <section id="flow" className="w-full px-8 py-20">
        <Reveal>
          <LifecycleShowcase />
        </Reveal>
      </section>

      <section className="bg-linear-to-b from-bg/0 via-surface/40 to-bg/0">
        <div className="w-full px-8 py-20">
          <Reveal>
            <div className="mb-8 flex items-end justify-between gap-4">
              <div>
                <p className="font-mono text-xs tracking-widest text-accent">CAPABILITIES</p>
                <h2 className="mt-2 text-[26px] font-semibold tracking-tight text-ink sm:text-[32px]">
                  为可审计的迁移而设计
                </h2>
              </div>
              <p className="hidden max-w-xs text-[13px] leading-6 text-ink2 lg:block">
                不是黑盒重写代码：每一步分析、计划、修改和验收都留下可追溯的证据。
              </p>
            </div>
            <FeatureBento />
          </Reveal>
        </div>
      </section>

      <section className="w-full px-8 py-20">
        <Reveal>
          <ScenariosTech />
        </Reveal>
      </section>

      <section className="bg-linear-to-b from-bg/0 via-sidebar to-bg/0">
        <div className="w-full px-8 py-20">
          <Reveal>
            <CTASection />
          </Reveal>
        </div>
      </section>

      <footer>
        <div className="flex w-full flex-wrap items-center justify-between gap-2 px-8 py-6 text-xs text-ink3">
          <span>Migration Agent · 本地单机部署</span>
          <span>React 19 · Vite · Tailwind CSS · 本地离线可用</span>
        </div>
      </footer>

      <AccessTokenDialog open={tokenOpen} onClose={() => setTokenOpen(false)} />
    </div>
  );
}
