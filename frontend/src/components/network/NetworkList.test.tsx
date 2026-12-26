import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { NearbyNetworkOut } from "../../api/generated";
import { makeNearby } from "../../test/nearbyFixture.ts";
import { NetworkList } from "./NetworkList.tsx";

type Options = { scanning?: boolean; busy?: boolean; retrySsid?: string; saveOnly?: boolean };

function renderList(networks: NearbyNetworkOut[], options: Options = {}) {
  const onScan = vi.fn();
  const onChoose = vi.fn();
  render(
    <NetworkList
      networks={networks}
      scanning={options.scanning ?? false}
      busy={options.busy ?? false}
      retrySsid={options.retrySsid}
      saveOnly={options.saveOnly}
      onScan={onScan}
      onChoose={onChoose}
    />,
  );
  // The button of a network, by the start of its name: the ⓘ button starts with « Détails ».
  const network = (ssid: string) => screen.getByRole("button", { name: new RegExp(`^${ssid}`) });
  return { onScan, onChoose, network };
}

describe("NetworkList", () => {
  it("only saves: a saved network is not chosen, the buttons say « Enregistrer », the search may freeze the image", () => {
    const { network } = renderList([makeNearby({ ssid: "Maison", saved: true }), makeNearby({ ssid: "Voisins" })], {
      saveOnly: true,
    });
    expect(network("Maison")).toBeDisabled();
    expect(network("Maison")).toHaveAccessibleName(/Enregistré/);
    expect(screen.getByText("L'image peut se figer un instant pendant la recherche.")).toBeInTheDocument();
    fireEvent.click(network("Voisins"));
    expect(screen.getByRole("button", { name: "Enregistrer" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Autre réseau…" }));
    expect(screen.getByRole("button", { name: "Enregistrer" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Rejoindre" })).not.toBeInTheDocument();
  });

  it("keeps the order of the babyphone, and names each network in full", () => {
    renderList([
      makeNearby({ ssid: "Voisins", signal: 20, has_5ghz: false }),
      makeNearby({ ssid: "Maison", signal: 90, saved: true }),
      makeNearby({ ssid: "Café", kind: "open", security: "" }),
    ]);
    const names = within(screen.getByRole("list"))
      .getAllByRole("listitem")
      .map((item) => within(item).getAllByRole("button")[0]);
    expect(names[0]).toHaveAccessibleName("Voisins protégé signal faible 2,4 GHz · l'image peut se figer");
    expect(names[1]).toHaveAccessibleName("Maison protégé signal excellent Enregistré · 5 GHz");
    expect(names[2]).toHaveAccessibleName("Café signal bon 5 GHz");
  });

  it.each([
    ["saved", { saved: true }],
    ["open", { kind: "open" as const, security: "" }],
  ])("chooses a %s network at once", (_case, changes) => {
    const { onChoose, network } = renderList([makeNearby({ ssid: "Maison", ...changes })]);
    fireEvent.click(network("Maison"));
    expect(onChoose).toHaveBeenCalledWith({ ssid: "Maison" });
    expect(screen.queryByLabelText("Mot de passe")).not.toBeInTheDocument();
  });

  it("asks the password of a protected network, and gives the focus back when given up", () => {
    const { onChoose, network } = renderList([makeNearby({ ssid: "Maison" })]);
    fireEvent.click(network("Maison"));
    expect(onChoose).not.toHaveBeenCalled();
    expect(screen.getByLabelText("Mot de passe")).toHaveFocus();
    fireEvent.click(screen.getByRole("button", { name: "Annuler" }));
    expect(screen.queryByLabelText("Mot de passe")).not.toBeInTheDocument();
    expect(network("Maison")).toHaveFocus();
  });

  it("sends the password typed, and forgets it once given up", () => {
    const { onChoose, network } = renderList([makeNearby({ ssid: "Maison" })]);
    fireEvent.click(network("Maison"));
    fireEvent.change(screen.getByLabelText("Mot de passe"), { target: { value: "12345678" } });
    fireEvent.click(screen.getByRole("button", { name: "Annuler" }));
    fireEvent.click(network("Maison"));
    expect(screen.getByLabelText("Mot de passe")).toHaveValue("");
    fireEvent.change(screen.getByLabelText("Mot de passe"), { target: { value: "abcdefgh" } });
    fireEvent.click(screen.getByRole("button", { name: "Rejoindre" }));
    expect(onChoose).toHaveBeenCalledWith({ ssid: "Maison", password: "abcdefgh" });
  });

  it.each([
    ["WPA2 802.1X", "Réseau d'entreprise : le babyphone ne peut pas le rejoindre."],
    ["WEP", "Sécurité WEP, trop ancienne : le babyphone ne peut pas le rejoindre."],
  ])("greys a %s network with its reason, saved or not", (security, reason) => {
    const { onChoose, network } = renderList([
      makeNearby({ ssid: "Bureau", security, kind: "unsupported", saved: true }),
    ]);
    expect(network("Bureau")).toBeDisabled();
    expect(network("Bureau")).toHaveTextContent(reason);
    fireEvent.click(network("Bureau"));
    expect(onChoose).not.toHaveBeenCalled();
  });

  it("shows and hides the details of a network", () => {
    renderList([makeNearby({ ssid: "Maison", signal: 70 })]);
    const info = screen.getByRole("button", { name: "Détails de Maison" });
    expect(info).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(info);
    expect(info).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByText("70 %")).toBeInTheDocument();
    fireEvent.click(info);
    expect(screen.queryByText("70 %")).not.toBeInTheDocument();
  });

  it("searches again with ↻, which warns that the Wi-Fi may drop", () => {
    const { onScan } = renderList([]);
    const scan = screen.getByRole("button", { name: "Relancer la recherche" });
    expect(scan).toHaveAccessibleDescription("Le Wi-Fi peut se couper un instant pendant la recherche.");
    fireEvent.click(scan);
    expect(onScan).toHaveBeenCalledTimes(1);
  });

  it("says that a search runs, and takes no second one", () => {
    renderList([makeNearby()], { scanning: true });
    expect(screen.getByRole("status")).toHaveTextContent("Recherche des réseaux…");
    expect(screen.getByRole("button", { name: "Relancer la recherche" })).toBeDisabled();
  });

  it("chooses nothing while the babyphone is busy", () => {
    const { network } = renderList([makeNearby({ ssid: "Maison", saved: true })], { busy: true });
    expect(network("Maison")).toBeDisabled();
    expect(screen.getByRole("button", { name: "Relancer la recherche" })).toBeDisabled();
  });

  it("opens « Autre réseau… » and gives the focus back when given up", () => {
    renderList([]);
    const other = screen.getByRole("button", { name: "Autre réseau…" });
    fireEvent.click(other);
    expect(screen.getByLabelText("Nom du réseau")).toHaveFocus();
    fireEvent.click(screen.getByRole("button", { name: "Annuler" }));
    expect(screen.queryByLabelText("Nom du réseau")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Autre réseau…" })).toHaveFocus();
  });

  it("asks again the password of the network it is told to retry, saved or not", () => {
    const { onChoose } = renderList([makeNearby({ ssid: "Maison", saved: true })], { retrySsid: "Maison" });
    fireEvent.change(screen.getByLabelText("Mot de passe"), { target: { value: "12345678" } });
    fireEvent.click(screen.getByRole("button", { name: "Rejoindre" }));
    expect(onChoose).toHaveBeenCalledWith({ ssid: "Maison", password: "12345678" });
  });

  it("asks again the password of a hidden network, which no list shows", () => {
    const { onChoose } = renderList([], { retrySsid: "Cachette" });
    expect(screen.getByRole("heading", { name: "Cachette" })).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Mot de passe"), { target: { value: "12345678" } });
    fireEvent.click(screen.getByRole("button", { name: "Rejoindre" }));
    expect(onChoose).toHaveBeenCalledWith({ ssid: "Cachette", password: "12345678", hidden: true });
  });

  it("gives the focus to « Autre réseau… » when the password of a hidden network is given up", () => {
    renderList([], { retrySsid: "Cachette" });
    fireEvent.click(screen.getByRole("button", { name: "Annuler" }));
    expect(screen.getByRole("button", { name: "Autre réseau…" })).toHaveFocus();
  });
});
