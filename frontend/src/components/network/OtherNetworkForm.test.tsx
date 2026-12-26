import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { OtherNetworkForm } from "./OtherNetworkForm.tsx";

function renderForm(busy = false) {
  const onChoose = vi.fn();
  const onCancel = vi.fn();
  render(<OtherNetworkForm saveOnly={false} busy={busy} onChoose={onChoose} onCancel={onCancel} />);
  const name = screen.getByLabelText("Nom du réseau");
  const send = screen.getByRole("button", { name: "Rejoindre" });
  const password = () => screen.getByLabelText<HTMLInputElement>("Mot de passe");
  const type = (field: HTMLElement, value: string) => fireEvent.change(field, { target: { value } });
  return { onChoose, onCancel, name, send, password, type };
}

describe("OtherNetworkForm", () => {
  it("sends a hidden network with its password, taken as typed, and empties the password", () => {
    const { onChoose, name, send, password, type } = renderForm();
    expect(name).toHaveFocus();
    expect(send).toBeDisabled();
    type(name, " Maison ");
    expect(send).toBeDisabled();
    type(password(), "12345678");
    fireEvent.click(send);
    expect(onChoose).toHaveBeenCalledWith({ ssid: " Maison ", password: "12345678", hidden: true });
    expect(password()).toHaveValue("");
  });

  it("sends an open network without a password", () => {
    const { onChoose, name, send, type } = renderForm();
    type(name, "Maison");
    fireEvent.click(screen.getByRole("radio", { name: "Ouvert, sans mot de passe" }));
    expect(screen.queryByLabelText("Mot de passe")).not.toBeInTheDocument();
    fireEvent.click(send);
    expect(onChoose).toHaveBeenCalledWith({ ssid: "Maison", hidden: true });
  });

  it("refuses a name longer than 32 bytes, and says so", () => {
    const { name, send, password, type } = renderForm();
    type(password(), "12345678");
    type(name, "é".repeat(17));
    expect(send).toBeDisabled();
    expect(screen.getByText("Ce nom est trop long pour un réseau Wi-Fi.")).toBeInTheDocument();
    type(name, "é".repeat(16));
    expect(send).toBeEnabled();
  });

  it("advises the owner of an iPhone to choose in the list", () => {
    renderForm();
    expect(screen.getByText(/Partage de connexion.*choisis-le dans la liste/)).toBeInTheDocument();
  });
});
