import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { PasswordForm } from "./PasswordForm.tsx";

function renderForm(busy = false) {
  const onSubmit = vi.fn();
  const onCancel = vi.fn();
  render(<PasswordForm saveOnly={false} ssid="Maison" busy={busy} onSubmit={onSubmit} onCancel={onCancel} />);
  const field = screen.getByLabelText<HTMLInputElement>("Mot de passe");
  const send = screen.getByRole("button", { name: "Rejoindre" });
  const type = (value: string) => fireEvent.change(field, { target: { value } });
  return { onSubmit, onCancel, field, send, type };
}

describe("PasswordForm", () => {
  it("test_the_password_field: hidden, shown by « Voir », emptied once sent, never completed by the browser", () => {
    const { onSubmit, field, send, type } = renderForm();
    expect(field).toHaveFocus();
    expect(field).toHaveAttribute("type", "password");
    expect(field).toHaveAttribute("autocomplete", "off");
    expect(field).not.toHaveAttribute("name");
    const show = screen.getByRole("button", { name: "Voir le mot de passe" });
    fireEvent.click(show);
    expect(field).toHaveAttribute("type", "text");
    expect(show).toHaveAttribute("aria-pressed", "true");

    type(' a "b"# \\ ');
    fireEvent.click(send);
    // Taken as typed.
    expect(onSubmit).toHaveBeenCalledWith(' a "b"# \\ ');
    expect(field).toHaveValue("");
    expect(field).toHaveAttribute("type", "password");
  });

  it("greys the sending under 8 characters, and for 64 signs that are not hexadecimal", () => {
    const { onSubmit, send, type, field } = renderForm();
    type("1234567");
    expect(send).toBeDisabled();
    fireEvent.submit(field.closest("form")!);
    expect(onSubmit).not.toHaveBeenCalled();
    type("12345678");
    expect(send).toBeEnabled();
    type("z".repeat(64));
    expect(send).toBeDisabled();
    type("a".repeat(64));
    expect(send).toBeEnabled();
  });

  it("greys the sending while the babyphone is busy", () => {
    const { send, type } = renderForm(true);
    type("12345678");
    expect(send).toBeDisabled();
  });

  it("gives up with « Annuler »", () => {
    const { onCancel, onSubmit } = renderForm();
    fireEvent.click(screen.getByRole("button", { name: "Annuler" }));
    expect(onCancel).toHaveBeenCalledTimes(1);
    expect(onSubmit).not.toHaveBeenCalled();
  });

  it("counts the characters as the babyphone does, not in UTF-16 units", () => {
    const { send, type, field } = renderForm();
    type("😀".repeat(4));
    expect(send).toBeDisabled();
    type("😀".repeat(8));
    expect(send).toBeEnabled();
    type("😀".repeat(63));
    expect(send).toBeEnabled();
    type("😀".repeat(64));
    expect(send).toBeDisabled();
    // `maxlength` counts UTF-16 units: it would cut a password that the babyphone takes.
    expect(field).not.toHaveAttribute("maxlength");
  });
});
