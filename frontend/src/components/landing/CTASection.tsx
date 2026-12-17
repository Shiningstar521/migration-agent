import { ArrowRight } from "lucide-react";
import { useNavigate } from "react-router";

import { Button } from "../ui";
import { CTAParticles } from "./CTAParticles";

/** Closing call-to-action: converging particles on the left, headline and actions on the right. */
export function CTASection() {
  const navigate = useNavigate();
  return (
    <div className="mx-auto grid w-full max-w-[1400px] items-center gap-8 px-8 lg:grid-cols-[1fr_1fr] lg:gap-12">
      <div className="h-[240px] w-full sm:h-[300px]">
        <CTAParticles />
      </div>
      <div className="lg:pl-6">
        <h2 className="text-[34px] font-semibold leading-[1.15] tracking-tight text-ink sm:text-[44px]">
          准备好开始
          <br />
          第一次迁移了吗？
        </h2>
        <div className="mt-8 flex flex-wrap items-center gap-3">
          <Button
            variant="primary"
            icon={<ArrowRight size={16} />}
            className="h-11 px-14"
            onClick={() => navigate("/app")}
          >
            开始迁移任务
          </Button>
        </div>
        <p className="mt-6 max-w-md text-[14px] leading-7 text-ink2">
          面向 Python 仓库的可审计依赖升级：配置模型、创建任务，让分析、修改与验收的每一步都有据可查。
        </p>
      </div>
    </div>
  );
}
