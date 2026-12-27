import { spawnSync } from "node:child_process";
import { join } from "node:path";
import { renderUnicodeCompact } from "uqr";
import { describe, expect, it } from "vitest";

const SCRIPT = join(import.meta.dirname, "wifiQr.mjs");

const draw = (input) => spawnSync(process.execPath, [SCRIPT], { input, encoding: "utf8" });

describe("wifiQr", () => {
  it("draws the QR code of the Wi-Fi with its special signs escaped", () => {
    const password = 'a\\b;c,d:e"f';
    const run = draw(JSON.stringify({ ssid: "Marmotte", password }));
    expect(run.status).toBe(0);
    expect(run.stdout).toContain(renderUnicodeCompact('WIFI:T:WPA;S:Marmotte;P:a\\\\b\\;c\\,d\\:e\\"f;;'));
    expect(run.stdout).toContain(`Password: ${password}`);
    expect(run.stdout).toContain("http://10.42.0.1");
  });

  it.each(["", "not json secret-word", '{"ssid":"Marmotte"}', "null"])("refuses %j without repeating it", (input) => {
    const run = draw(input);
    expect(run.status).toBe(1);
    expect(run.stdout).toBe("");
    expect(run.stderr).toContain("no QR code");
    expect(run.stderr).not.toContain("secret-word");
  });
});
