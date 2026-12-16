import { CheckCircle2, XCircle } from "lucide-react";

import type { ModelSettings } from "../../api/types";
import { Badge } from "../ui";

export function ModelSettingsStatus({ settings }: { settings: ModelSettings | null }) {
  if (!settings || !settings.configured) {
    return (
      <Badge tone="danger">
        <XCircle size={12} /> 未配置
      </Badge>
    );
  }
  if (settings.source === "env") {
    return (
      <Badge tone="success">
        <CheckCircle2 size={12} /> Key 来自环境变量
      </Badge>
    );
  }
  return (
    <Badge tone="success">
      <CheckCircle2 size={12} /> 已配置
    </Badge>
  );
}
