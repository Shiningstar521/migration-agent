import { render, screen } from "@testing-library/react";

import type { EventModel } from "../../src/api/types";
import { EventTimeline } from "../../src/components/EventTimeline";

const events: EventModel[] = [
  {
    id: 2,
    type: "unknown_custom",
    payload: { detail: "x" },
    created_at: null,
  },
  {
    id: 1,
    type: "plan_approved",
    payload: { approved: true },
    created_at: "2026-12-15T10:00:00Z",
  },
];

it("renders events ascending with friendly labels and raw payloads", () => {
  render(<EventTimeline events={events} />);

  const items = screen.getAllByTestId("event-item");
  expect(items.map((item) => item.getAttribute("data-event-id"))).toEqual(["1", "2"]);
  expect(screen.getByText("计划已批准")).toBeInTheDocument();
  expect(screen.getByText("unknown_custom")).toBeInTheDocument();
  expect(screen.getByText(/"detail": "x"/)).toBeInTheDocument();
});

it("renders an empty state", () => {
  render(<EventTimeline events={[]} />);

  expect(screen.getByText("暂无事件记录")).toBeInTheDocument();
});
