import { cloneElement, isValidElement, useId, type ReactElement, type ReactNode } from "react";

import { cn } from "../../lib/cn";

export const inputCls =
  "w-full rounded-lg border border-line bg-surface px-3 py-2 text-sm text-ink placeholder:text-ink3 transition-colors focus:border-focus focus:outline-none focus:ring-2 focus:ring-focus/20 disabled:opacity-60";

export const selectCls = cn(inputCls, "appearance-none pr-8");

export function Field({
  label,
  hint,
  error,
  required,
  htmlFor,
  children,
  className,
}: {
  label: string;
  hint?: string;
  error?: string;
  required?: boolean;
  htmlFor?: string;
  children: ReactNode;
  className?: string;
}) {
  const generatedId = useId();
  const isNativeControl =
    isValidElement(children) &&
    typeof children.type === "string" &&
    ["input", "textarea", "select"].includes(children.type);
  const existingId = isNativeControl ? (children.props as { id?: unknown }).id : undefined;
  const controlId =
    htmlFor ?? (typeof existingId === "string" && existingId ? existingId : generatedId);
  const control =
    isNativeControl && existingId !== controlId
      ? cloneElement(children as ReactElement<{ id?: string }>, { id: controlId })
      : children;
  return (
    <div className={cn("block", className)}>
      <label
        htmlFor={controlId}
        className="mb-1.5 flex items-baseline gap-1 text-[13px] font-medium text-ink"
      >
        {label}
        {required ? <span className="text-danger">*</span> : null}
      </label>
      {control}
      {error ? (
        <span className="mt-1 block text-xs text-danger">{error}</span>
      ) : hint ? (
        <span className="mt-1 block text-xs leading-5 text-ink3">{hint}</span>
      ) : null}
    </div>
  );
}

export function CheckboxField({
  label,
  checked,
  onChange,
}: {
  label: string;
  checked: boolean;
  onChange: (checked: boolean) => void;
}) {
  return (
    <label className="flex items-center gap-2 text-[13px] text-ink2">
      <input
        type="checkbox"
        checked={checked}
        onChange={(event) => onChange(event.target.checked)}
        className="h-3.5 w-3.5 accent-[var(--color-accent)]"
      />
      {label}
    </label>
  );
}
