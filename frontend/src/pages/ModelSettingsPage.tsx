import { useLocation, useNavigate } from "react-router";
import { ArrowLeft } from "lucide-react";

import { ModelScopeNotice } from "../components/settings/ModelScopeNotice";
import { ModelSettingsForm } from "../components/settings/ModelSettingsForm";
import { ModelSettingsStatus } from "../components/settings/ModelSettingsStatus";
import { Alert, Button, Spinner } from "../components/ui";
import { useModelSettings } from "../hooks/useModelSettings";

export function ModelSettingsPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const { status, settings, error, refresh } = useModelSettings();
  // Direct navigation to this page has no in-app history; go to the workspace root.
  // Otherwise go back to the exact task page the user came from.
  const goBack = () => {
    if (location.key !== "default") {
      navigate(-1);
    } else {
      navigate("/app");
    }
  };
  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto max-w-[640px] px-4 py-6 sm:px-6 sm:py-8">
        <div className="mb-6">
          <Button
            variant="ghost"
            size="sm"
            icon={<ArrowLeft size={15} />}
            onClick={goBack}
          >
            返回工作区
          </Button>
        </div>

        <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-[28px] font-semibold leading-tight tracking-tight text-ink">模型设置</h1>
            <p className="mt-1.5 text-[13px] text-ink2">
              配置执行 Agent 与对话 Agent 使用的模型。保存后立即生效，可随时修改或清除。
            </p>
          </div>
          <ModelSettingsStatus settings={settings} />
        </div>

        {status === "loading" && !settings ? (
          <div className="space-y-4 rounded-2xl border border-line bg-surface p-6">
            <div className="flex items-center gap-2 text-sm text-ink3">
              <Spinner /> 加载模型设置…
            </div>
            <div className="h-10 animate-pulse rounded-lg bg-muted" />
            <div className="h-10 animate-pulse rounded-lg bg-muted" />
            <div className="h-10 animate-pulse rounded-lg bg-muted" />
          </div>
        ) : status === "error" && !settings ? (
          <Alert
            tone="danger"
            action={
              <Button variant="secondary" size="sm" onClick={() => void refresh()}>
                重试
              </Button>
            }
          >
            {error ?? "加载模型设置失败"}
          </Alert>
        ) : settings ? (
          <>
            {status === "error" ? (
              <Alert
                tone="danger"
                className="mb-4"
                action={
                  <Button variant="secondary" size="sm" onClick={() => void refresh()}>
                    重试
                  </Button>
                }
              >
                {error ?? "刷新模型设置失败，当前显示上次加载的结果"}
              </Alert>
            ) : null}
            <ModelSettingsForm settings={settings} />
          </>
        ) : null}

        <ModelScopeNotice />
      </div>
    </div>
  );
}
