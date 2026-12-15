import { render, screen } from "@testing-library/react";

import { StatusTag } from "../../src/components/StatusTag";

it("renders known statuses in Chinese", () => {
  render(<StatusTag status="awaiting_confirmation" />);

  expect(screen.getByText("等待确认")).toBeInTheDocument();
});

it("renders unknown statuses unchanged", () => {
  render(<StatusTag status="weird" />);

  expect(screen.getByText("weird")).toBeInTheDocument();
});
