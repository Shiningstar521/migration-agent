import { Link } from "react-router";

export function NotFoundPage() {
  return (
    <div className="flex h-screen flex-col items-center justify-center gap-3 bg-bg px-6 text-center">
      <p className="font-mono text-sm text-ink3">404</p>
      <h1 className="text-2xl font-semibold tracking-tight text-ink">页面不存在</h1>
      <Link to="/" className="text-sm font-medium text-accent hover:underline">
        返回首页
      </Link>
    </div>
  );
}
