import { Link, NavLink, Outlet } from "react-router";

import { TokenSettings } from "../components/TokenSettings";
import "./AppLayout.css";

function navClass({ isActive }: { isActive: boolean }): string {
  return isActive ? "main-nav__link main-nav__link--active" : "main-nav__link";
}

export function AppLayout() {
  return (
    <div className="app-shell">
      <a className="skip-link" href="#main-content">
        跳到主要内容
      </a>
      <header className="masthead">
        <div className="masthead__inner">
          <Link to="/tasks" className="brand" aria-label="Migration Agent 首页">
            <span className="brand__kicker">Pydantic V1 → V2 / Local Audit</span>
            <span className="brand__title">Migration Agent</span>
          </Link>
          <nav className="main-nav" aria-label="主导航">
            <NavLink to="/tasks" end className={navClass}>
              任务列表
            </NavLink>
            <NavLink to="/tasks/new" className={navClass}>
              新建任务
            </NavLink>
          </nav>
          <div className="masthead__tools">
            <TokenSettings />
            <span className="masthead__meta">HOST · WORKSPACE</span>
          </div>
        </div>
      </header>
      <main id="main-content" className="main-content" tabIndex={-1}>
        <Outlet />
      </main>
      <footer className="site-footer">
        <span>Migration Agent · 单用户本机工作台</span>
        <span className="mono">REST / SSE / MONACO DIFF</span>
      </footer>
    </div>
  );
}
