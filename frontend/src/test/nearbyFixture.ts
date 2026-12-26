import type { NearbyNetworkOut } from "../api/generated";

/** A network in range as the babyphone lists it: protected, unsaved and on 5 GHz unless `changes` says otherwise. */
export function makeNearby(changes: Partial<NearbyNetworkOut> = {}): NearbyNetworkOut {
  const ssid = changes.ssid ?? "Livebox-1234";
  return {
    id: ssid,
    ssid,
    signal: 70,
    has_5ghz: true,
    channel: 40,
    rate: "270 Mbit/s",
    security: "WPA2",
    kind: "password",
    saved: false,
    ...changes,
  };
}
