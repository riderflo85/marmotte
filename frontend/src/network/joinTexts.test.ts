import { describe, expect, it } from "vitest";

import { JoinReason } from "../api/generated";
import { joinFailureText, joiningText } from "./joinTexts.ts";

describe("joiningText", () => {
  it("is the sentence of the design, with the name of the network", () => {
    expect(joiningText("Livebox-1234")).toBe(
      "Le babyphone rejoint « Livebox-1234 », son Wi-Fi va disparaître. Remets ton téléphone sur ce réseau, puis ouvre Marmotte dans 2 minutes environ. Si le Wi-Fi du babyphone réapparaît, reviens ici : la page dira pourquoi.",
    );
  });
});

describe("joinFailureText", () => {
  it.each([
    [JoinReason.WRONG_PASSWORD, "Mot de passe refusé pour « Maison »."],
    [JoinReason.NOT_FOUND, "Réseau introuvable : « Maison »."],
    [JoinReason.NO_ADDRESS, "Pas d'adresse reçue de « Maison »."],
    [JoinReason.NO_INTERNET, "Ce réseau n'a pas internet : « Maison »."],
    [JoinReason.FAILED, "La connexion à « Maison » a échoué."],
  ])("says why for %s", (reason, text) => {
    expect(joinFailureText({ ssid: "Maison", reason })).toBe(text);
  });
});
