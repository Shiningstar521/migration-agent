import { useState } from "react";
import { useNavigate } from "react-router";
import {
  ArrowRight,
  CheckCircle2,
  Eye,
  FileCode2,
  GitCompareArrows,
  History,
  KeyRound,
  PauseCircle,
  PlayCircle,
  ShieldCheck,
  Sparkles,
} from "lucide-react";

import { AccessTokenDialog } from "../components/layout/AccessTokenDialog";
import { Logo } from "../components/layout/Logo";
import { Badge, Button } from "../components/ui";
import { useAccessToken } from "../lib/token";

const FEATURES = [
  {
    icon: Eye,
    title: "只读分析与计划确认",
    text: "静态分析提取 Pydantic V1 候选与跨文件引用，先产出可审阅的迁移计划，经你批准后才修改代码。",
  },
  {
    icon: ShieldCheck,
    title: "隔离副本与独立验收",
    text: "所有改动发生在任务副本中，源仓库保持只读；验收契约在副本之外独立运行，结果不可被仓库内测试篡改。",
  },
  {
    icon: PauseCircle,
    title: "实时事件与可暂停执行",
    text: "每一步模型调用、工具调用与补丁应用都以事件流实时展示；任务可随时暂停并在检查点原地继续。",
  },
  {
    icon: GitCompareArrows,
    title: "结果审查与补丁导出",
    text: "并排查看每个变更文件的 Diff、验收输出与产物清单，一键导出可直接 git apply 的 agent.diff。",
  },
];

const FLOW = [
  { no: "01", title: "创建任务", text: "填写仓库与验收契约路径，保存为草稿" },
  { no: "02", title: "开始并确认计划", text: "Agent 分析后给出计划，等待你批准" },
  { no: "03", title: "实时执行", text: "事件实时刷新，可暂停、可继续" },
  { no: "04", title: "审查并导出", text: "查看 Diff 与验收结果，导出补丁" },
];

export function LandingPage() {
  const navigate = useNavigate();
  const [tokenOpen, setTokenOpen] = useState(false);
  const { configured } = useAccessToken();

  return (
    <div className="h-screen overflow-y-auto bg-bg">
      <header className="mx-auto flex max-w-6xl items-center justify-between gap-3 px-6 py-5">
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
        </div>
      </header>

      <section className="mx-auto grid max-w-6xl items-center gap-10 px-6 pb-16 pt-10 lg:grid-cols-[1.05fr_0.95fr] lg:pt-16">
        <div>
          <Badge tone="accent" className="mb-5 px-2.5 py-1 text-xs">
            <Sparkles size={12} /> Pydantic V1 → V2 迁移工作台
          </Badge>
          <h1 className="text-[40px] font-semibold leading-[1.15] tracking-tight text-ink sm:text-[52px]">
            把依赖升级交给
            <br />
            可审计的迁移 Agent
          </h1>
          <p className="mt-5 max-w-xl text-[15px] leading-7 text-ink2">
            面向 Python 仓库的依赖升级与迁移平台：只读分析、计划确认、隔离副本执行、独立验收、Diff 审查与补丁导出，
            每一步都有迹可循。
          </p>
          <div className="mt-8 flex flex-wrap items-center gap-3">
            <Button variant="primary" icon={<ArrowRight size={16} />} onClick={() => navigate("/app")}>
              开始体验
            </Button>
            <Button
              variant="secondary"
              onClick={() => document.getElementById("flow")?.scrollIntoView({ behavior: "smooth" })}
            >
              查看工作流程
            </Button>
          </div>
          <p className="mt-5 text-xs text-ink3">本地单机部署 · 数据与仓库不出本机 · 模型与密钥由你自行配置</p>
        </div>

        <div className="relative">
          <div className="rounded-2xl border border-line bg-surface p-4">
            <div className="flex items-center justify-between border-b border-line pb-3">
              <span className="flex items-center gap-2 text-[13px] font-medium text-ink">
                <FileCode2 size={15} className="text-accent" />
                计费模块 · 迁移计划
              </span>
              <Badge tone="warning">等待人工确认</Badge>
            </div>
            <div className="space-y-2.5 pt-3 text-[13px] leading-6 text-ink2">
              <p>将 Pydantic V1 的 validator 与 Config.orm_mode 迁移到 V2 的 field_validator 与 ConfigDict，保持对外行为不变。</p>
              {["迁移模型定义 sample_app/models.py", "迁移子类配置 sample_app/schemas.py", "运行独立验收 test_contract.py"].map(
                (step, index) => (
                  <div key={step} className="flex items-center gap-2.5 rounded-lg bg-muted/60 px-3 py-2">
                    <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-surface text-[11px] font-semibold text-accent">
                      {index + 1}
                    </span>
                    <span className="truncate">{step}</span>
                  </div>
                ),
              )}
            </div>
            <div className="mt-4 flex items-center justify-between border-t border-line pt-3">
              <span className="flex items-center gap-1.5 text-xs text-success">
                <CheckCircle2 size={14} /> 源仓库保持只读
              </span>
              <div className="flex gap-2">
                <span className="rounded-lg border border-line px-3 py-1.5 text-xs text-ink2">拒绝计划</span>
                <span className="rounded-lg bg-accent px-3 py-1.5 text-xs font-medium text-white">批准并执行</span>
              </div>
            </div>
          </div>
          <div className="absolute -bottom-4 -left-4 hidden items-center gap-2 rounded-xl border border-line bg-surface px-3 py-2 text-xs text-ink2 sm:flex">
            <History size={14} className="text-accent" /> 事件实时刷新 · 可暂停继续
          </div>
        </div>
      </section>

      <section className="border-y border-line bg-surface/60">
        <div className="mx-auto max-w-6xl px-6 py-14">
          <h2 className="text-[28px] font-semibold tracking-tight text-ink">为可审计的迁移而设计</h2>
          <p className="mt-2 max-w-2xl text-sm leading-6 text-ink2">
            不是黑盒重写代码：每一步分析、计划、修改和验收都留下可追溯的证据。
          </p>
          <div className="mt-8 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {FEATURES.map((feature) => (
              <div key={feature.title} className="rounded-2xl border border-line bg-surface p-5">
                <span className="mb-3 inline-flex h-9 w-9 items-center justify-center rounded-xl bg-accent-soft text-accent">
                  <feature.icon size={18} />
                </span>
                <h3 className="text-[15px] font-semibold text-ink">{feature.title}</h3>
                <p className="mt-2 text-[13px] leading-6 text-ink2">{feature.text}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      <section id="flow" className="mx-auto max-w-6xl px-6 py-16">
        <h2 className="text-[28px] font-semibold tracking-tight text-ink">四步完成一次可审计的迁移</h2>
        <div className="mt-8 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {FLOW.map((step) => (
            <div key={step.no} className="rounded-2xl border border-line bg-surface p-5">
              <span className="font-mono text-xs tracking-widest text-accent">{step.no}</span>
              <h3 className="mt-2 text-[15px] font-semibold text-ink">{step.title}</h3>
              <p className="mt-1.5 text-[13px] leading-6 text-ink2">{step.text}</p>
            </div>
          ))}
        </div>
        <div className="mt-10 flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-line bg-sidebar px-6 py-5">
          <div className="flex items-center gap-3">
            <PlayCircle size={20} className="text-accent" />
            <div>
              <p className="text-sm font-medium text-ink">准备好开始第一次迁移了吗？</p>
              <p className="text-xs text-ink3">首次使用请先在「模型设置」中配置模型，再创建任务。</p>
            </div>
          </div>
          <Button variant="primary" icon={<ArrowRight size={16} />} onClick={() => navigate("/app")}>
            进入工作台
          </Button>
        </div>
      </section>

      <footer className="border-t border-line">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-2 px-6 py-6 text-xs text-ink3">
          <span>Migration Agent · 本地单机部署</span>
          <span>React 19 · Vite · Tailwind CSS · 本地离线可用</span>
        </div>
      </footer>

      <AccessTokenDialog open={tokenOpen} onClose={() => setTokenOpen(false)} />
    </div>
  );
}
