import { render, screen } from "@testing-library/react";

import App from "../src/App";

it("renders the application shell", () => {
  render(<App />);
  expect(screen.getByText("Migration Agent")).toBeInTheDocument();
});
