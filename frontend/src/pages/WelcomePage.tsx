import { useNavigate } from "react-router";
import { Plus, Sparkles } from "lucide-react";

import { Button } from "../components/ui";

export function WelcomePage() {
  const navigate = useNavigate();
  return (
    <div className="flex h-full flex-col items-center justify-center overflow-y-auto px-6 py-10 text-center">
      <span className="mb-5 inline-flex h-14 w-14 items-center justify-center rounded-2xl bg-accent text-white">
        <Sparkles size={26} strokeWidth={2.2} />
      </span>
      <h1 className="text-[28px] font-semibold leading-tight tracking-tight text-ink">开始一个新任务</h1>
      <p className="mt-2.5 max-w-md text-[13.5px] leading-6 text-ink2">
        描述仓库与验收契约，Agent 会先生成迁移计划，经你确认后执行。
      </p>
      <Button
        variant="primary"
        icon={<Plus size={16} />}
        className="mt-7"
        onClick={() => navigate("/app/tasks/new")}
      >
        新建迁移任务
      </Button>
    </div>
  );
}
