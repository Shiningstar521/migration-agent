import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { ThemeMenu } from "../../src/components/layout/ThemeMenu";
import { ThemeProvider } from "../../src/providers/ThemeProvider";

function renderMenu(variant: "icon" | "row" = "icon") {
  return render(
    <ThemeProvider>
      <ThemeMenu variant={variant} />
    </ThemeProvider>,
  );
}

describe("ThemeMenu", () => {
  afterEach(() => {
    window.localStorage.clear();
    document.documentElement.classList.remove("dark");
  });

  it("renders the icon trigger with an accessible label", () => {
    renderMenu();
    expect(screen.getByRole("button", { name: "外观主题" })).toBeInTheDocument();
  });

  it("opens the menu with all three options", async () => {
    renderMenu();
    fireEvent.pointerDown(screen.getByRole("button", { name: "外观主题" }), { button: 0 });
    expect(await screen.findByText("跟随系统")).toBeInTheDocument();
    expect(screen.getByText("浅色")).toBeInTheDocument();
    expect(screen.getByText("深色")).toBeInTheDocument();
  });

  it("persists the selected theme and applies the dark class", async () => {
    renderMenu();
    fireEvent.pointerDown(screen.getByRole("button", { name: "外观主题" }), { button: 0 });
    fireEvent.click(await screen.findByText("深色"));
    expect(window.localStorage.getItem("ma.theme")).toBe("dark");
    expect(document.documentElement).toHaveClass("dark");
  });

  it("renders a full row with the current preference label in the sidebar", () => {
    window.localStorage.setItem("ma.theme", "light");
    renderMenu("row");
    expect(screen.getByText("外观主题")).toBeInTheDocument();
    expect(screen.getByText("浅色")).toBeInTheDocument();
  });
});
