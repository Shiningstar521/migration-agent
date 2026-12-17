import {
  CheckCircle2,
  ClipboardCheck,
  Eye,
  FileCode2,
  GitCompareArrows,
  History,
  Layers,
  ListTree,
  ShieldCheck,
} from "lucide-react";

export interface LifecycleStep {
  no: string;
  title: string;
  short: string;
  description: string;
  details: string[];
  icon: typeof Eye;
}

/** Six stages mapped to the platform's real workflow. */
export const LIFECYCLE_STEPS: LifecycleStep[] = [
  {
    no: "01",
    title: "只读分析",
    short: "分析",
    description: "静态扫描源仓库，定位 Pydantic V1 候选与跨文件引用，源仓库全程只读。",
    details: ["识别 @validator 等旧式写法", "梳理跨文件引用链", "生成只读候选清单"],
    icon: Eye,
  },
  {
    no: "02",
    title: "生成计划",
    short: "计划",
    description: "产出结构化的迁移计划，逐文件列出改动意图，交由你审阅。",
    details: ["逐文件列出改动意图", "标注执行顺序与依赖", "计划可审阅、可调整"],
    icon: FileCode2,
  },
  {
    no: "03",
    title: "人工确认",
    short: "确认",
    description: "计划未经批准不修改任何代码；你可以批准、拒绝或补充任务描述。",
    details: ["未经批准不落盘", "可批准、拒绝或补充描述", "确认后才进入执行"],
    icon: ShieldCheck,
  },
  {
    no: "04",
    title: "隔离执行",
    short: "执行",
    description: "在隔离副本中调用模型与应用补丁，每一步都以事件流实时呈现。",
    details: ["改动只写入隔离副本", "模型与工具调用实时可见", "可随时暂停与继续"],
    icon: ListTree,
  },
  {
    no: "05",
    title: "独立验收",
    short: "验收",
    description: "验收契约在副本之外独立运行，结果无法被仓库内的测试篡改。",
    details: ["契约在副本之外运行", "结果不受仓库内测试影响", "验收通过才进入审查"],
    icon: CheckCircle2,
  },
  {
    no: "06",
    title: "审查导出",
    short: "审查",
    description: "并排查看每个文件的 Diff 与验收输出，一键导出可 git apply 的补丁。",
    details: ["并排审查每处变更", "结合验收输出判断", "导出可直接应用的补丁"],
    icon: GitCompareArrows,
  },
];

export const PRINCIPLES = [
  { title: "源仓库只读", text: "分析与执行均在副本进行", icon: ShieldCheck },
  { title: "隔离副本", text: "改动不触碰原始文件", icon: Layers },
  { title: "全程可追溯", text: "每步留有事件与检查点", icon: History },
  { title: "独立验收", text: "契约在副本之外运行", icon: ClipboardCheck },
];

export interface BentoCard {
  title: string;
  text: string;
  icon: typeof Eye;
  accent?: boolean;
  tag?: string;
  highlights?: string[];
}

export const BENTO_CARDS: BentoCard[] = [
  {
    title: "隔离副本 + 独立验收",
    text: "所有改动发生在任务副本，源仓库全程只读；验收契约在副本之外独立执行，结果不可被仓库内测试篡改，每一步都留下可追溯的证据。",
    icon: ShieldCheck,
    accent: true,
    highlights: ["源仓库只读", "副本内执行", "契约外验收"],
  },
  {
    title: "实时事件流",
    text: "模型调用、工具调用与补丁应用逐条呈现，进度一目了然；可随时暂停，并在检查点安全继续，不丢失已完成的改动。",
    icon: ListTree,
    tag: "全程可追溯",
  },
  {
    title: "计划确认",
    text: "先分析、后计划、再执行，逐文件列出改动意图。未经人工批准不落盘任何改动，你可以在执行前审阅与调整计划。",
    icon: FileCode2,
    tag: "人工把关",
  },
  {
    title: "Diff 审查与导出",
    text: "并排查看每个文件的变更与验收输出，逐处确认后一键导出 agent.diff，可直接用 git apply 应用到你的仓库。",
    icon: GitCompareArrows,
    tag: "可交付补丁",
  },
];

export const SCENARIOS = [
  {
    tag: "字段校验器",
    title: "@validator → @field_validator",
    text: "迁移 V1 校验器并调整签名，保持校验行为与错误消息不变。",
    from: "@validator('price')\ndef check(v): ...",
    to: "@field_validator('price')\n@classmethod\ndef check(cls, v): ...",
  },
  {
    tag: "模型配置",
    title: "Config.orm_mode → ConfigDict",
    text: "把内部类 Config 改为 model_config，保留 from_attributes 语义。",
    from: "class Config:\n    orm_mode = True",
    to: "model_config = ConfigDict(\n    from_attributes=True)",
  },
  {
    tag: "跨文件引用",
    title: "沿调用链定位受影响模型",
    text: "静态分析引用关系，避免只改一处而遗漏关联定义。",
    from: "models.py → schemas.py\n引用 3 处待同步",
    to: "3 处引用已定位\n一并纳入迁移计划",
  },
];

export const TECH_GROUPS = [
  { label: "前端", items: ["React 19", "TypeScript", "Vite 8", "Tailwind CSS v4", "Monaco"] },
  { label: "后端", items: ["FastAPI", "LangGraph", "Celery", "PostgreSQL / SQLite"] },
  { label: "部署", items: ["本地单机", "离线可用", "Bearer 令牌", "路径白名单"] },
];
