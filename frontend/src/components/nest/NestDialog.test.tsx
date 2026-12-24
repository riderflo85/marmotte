import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { NestDialog } from "./NestDialog.tsx";

describe("NestDialog", () => {
  it("closes on the close of the browser, not on a late event of a window that is open again", async () => {
    // GIVEN an open window
    const onClose = vi.fn();
    render(
      <NestDialog labelledBy="title" onClose={onClose} locked={false}>
        <h2 id="title">Title</h2>
      </NestDialog>,
    );
    const dialog = screen.getByRole<HTMLDialogElement>("dialog");

    // WHEN the event of an earlier `close()` comes late (React runs the effects twice in development)
    fireEvent(dialog, new Event("close"));

    // THEN
    expect(onClose).not.toHaveBeenCalled();

    // WHEN the browser closed it
    dialog.close();

    // THEN
    await waitFor(() => expect(onClose).toHaveBeenCalledOnce());
  });
});
