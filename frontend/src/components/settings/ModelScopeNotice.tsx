import { Info } from "lucide-react";

export function ModelScopeNotice() {
  return (
    <section
      className="mt-5 rounded-2xl border border-line bg-info-soft/40 p-5"
      aria-label="生效范围"
    >
      <h2 className="flex items-center gap-2 text-[14px] font-semibold text-ink">
        <Info size={16} className="text-info" />
        生效范围
      </h2>
      <ul className="mt-3 space-y-2 text-[13px] leading-6 text-ink2">
        <li className="flex gap-2">
          <span className="shrink-0 font-medium text-ink">对话 Agent：</span>
          下一条消息立即使用新模型，无需重启服务。
        </li>
        <li className="flex gap-2">
          <span className="shrink-0 font-medium text-ink">执行 Agent：</span>
          下一个新开始的任务生效；正在运行的任务不会中途切换模型。
        </li>
        <li className="flex gap-2">
          <span className="shrink-0 font-medium text-ink">清除设置：</span>
          回退到环境变量（DEEPSEEK_API_KEY 等）；两者都没有时无法创建任务与发起对话。
        </li>
        <li className="flex gap-2">
          <span className="shrink-0 font-medium text-danger">安全提示：</span>
          API Key 以明文保存在本机数据库中，仅依赖本机文件权限保护，请勿在共享电脑上保存生产密钥。
        </li>
      </ul>
    </section>
  );
}
