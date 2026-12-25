import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { QrCode } from "./QrCode.tsx";
import { qrModules, qrPng } from "./qrPng.ts";

const TEXT = "https://marmotte.example";

/** The dark modules of the `<path>` of the SVG, as "x,y". */
function drawn(path: string): string[] {
  return [...path.matchAll(/M(\d+) (\d+)/g)].map((match) => `${match[1]},${match[2]}`);
}

function dark(): string[] {
  return qrModules(TEXT).flatMap((row, y) => row.flatMap((on, x) => (on ? [`${x},${y}`] : [])));
}

describe("qrModules", () => {
  it("has a white margin of 4 modules", () => {
    const modules = qrModules(TEXT);
    const margin = modules.length - 4;
    expect(modules.slice(0, 4).flat()).not.toContain(true);
    expect(modules.every((row) => !row.slice(0, 4).includes(true) && !row.slice(margin).includes(true))).toBe(true);
    // The finder pattern starts right after it.
    expect(modules[4]?.[4]).toBe(true);
  });
});

describe("QrCode", () => {
  it("draws the modules in black on white, whatever the theme", () => {
    // GIVEN, WHEN
    render(<QrCode text={TEXT} label="Adresse de l'app" />);

    // THEN fixed colours in the image itself: no style of the theme can reach them
    const image = screen.getByRole("img", { name: "Adresse de l'app" });
    expect(image.querySelector("rect")).toHaveAttribute("fill", "#fff");
    expect(image.querySelector("path")).toHaveAttribute("fill", "#000");
    expect(drawn(image.querySelector("path")?.getAttribute("d") ?? "")).toEqual(dark());
  });
});

describe("qrPng", () => {
  it("draws a PNG from the same modules", async () => {
    // GIVEN a canvas that notes what is painted
    const painted: [string, number, number, number, number][] = [];
    const context = {
      fillStyle: "",
      fillRect(x: number, y: number, width: number, height: number) {
        painted.push([this.fillStyle, x, y, width, height]);
      },
    };
    const canvas = {
      width: 0,
      height: 0,
      getContext: () => context,
      toBlob: (done: BlobCallback, type: string) => done(new Blob(["png"], { type })),
    };

    // WHEN
    const file = await qrPng(TEXT, () => canvas as unknown as HTMLCanvasElement);

    // THEN large, white everywhere, then each dark module in black
    const size = canvas.width;
    const scale = size / qrModules(TEXT).length;
    expect(size).toBeGreaterThanOrEqual(600);
    expect(painted[0]).toEqual(["#fff", 0, 0, size, size]);
    expect(painted.slice(1).map(([, x, y]) => `${x / scale},${y / scale}`)).toEqual(dark());
    expect(painted.slice(1).every(([style, , , width]) => style === "#000" && width === scale)).toBe(true);
    expect(file).toMatchObject({ name: "marmotte.png", type: "image/png" });
  });

  it("gives nothing when the browser cannot draw", async () => {
    const createCanvas = vi.fn(() => ({ getContext: () => null }) as unknown as HTMLCanvasElement);
    await expect(qrPng(TEXT, createCanvas)).resolves.toBeNull();
  });
});
