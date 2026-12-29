import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { getStateQueryKey } from "../api/generated/@tanstack/react-query.gen";
import type { StateOut } from "../api/generated";
import { type DeepPartial, makePhone, makeState } from "../test/stateFixture.ts";
import { streamIs } from "../test/stream.ts";
import { FailureWarning } from "./FailureWarning.tsx";
import styles from "./ProblemBanner.module.css";

function renderWarning(overrides: DeepPartial<StateOut>): void {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  queryClient.setQueryData(getStateQueryKey(), makeState({ recipients: [makePhone()], ...overrides }));
  render(
    <QueryClientProvider client={queryClient}>
      <FailureWarning />
    </QueryClientProvider>,
  );
}

describe("FailureWarning", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("shows nothing when nothing is failing", () => {
    // GIVEN / WHEN
    renderWarning({});

    // THEN
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("shows the gravest warning only, strongly when the alerts are cut", () => {
    // GIVEN a detection and a sending that failed
    renderWarning({ detection: { warning: "failed" }, sending: { warning: "failed" } });

    // THEN
    expect(screen.getByRole("alert")).toHaveTextContent("La détection est en panne.");
    expect(screen.getByRole("alert")).toHaveClass(styles.strong!);
    expect(screen.queryByText("Envoi des notifications en panne")).not.toBeInTheDocument();
  });

  it("shows a warning that does not cut the alerts plainly", () => {
    // GIVEN
    renderWarning({ sending: { warning: "failed" } });

    // THEN
    expect(screen.getByRole("status")).toHaveTextContent(
      "Pendant une Sieste, les alertes de pleur passent par le service de secours.",
    );
    expect(screen.getByRole("status")).not.toHaveClass(styles.strong!);
  });

  it("is greyed while the app waits again for a message", () => {
    // GIVEN
    streamIs({ status: "connecting", lastMessageAt: Date.now(), reachedSinceOpening: true });

    // WHEN
    renderWarning({ detection: { warning: "failed" } });

    // THEN
    expect(screen.getByRole("alert")).toHaveAttribute("data-stale", "true");
  });

  it("leaves the room to the message of the cut when the babyphone says nothing", () => {
    // GIVEN
    streamIs({ status: "silent", lastMessageAt: Date.now(), reachedSinceOpening: true });

    // WHEN
    renderWarning({ detection: { warning: "failed" } });

    // THEN
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});
