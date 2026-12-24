/*
 * The QR code of the address of the app: its modules, and the PNG drawn from them for the share sheet. All of it is
 * made in the page, nothing is asked outside.
 */
import { encode } from "uqr";

/** The white margin around the code, in modules: what a reader asks for. */
const MARGIN = 4;

/** The pixels of one module of the PNG: large enough to be scanned from another screen. */
const MODULE_PIXELS = 20;

/** The modules of the code, margin included: `true` is dark. */
export function qrModules(text: string): boolean[][] {
  return encode(text, { ecc: "M", border: MARGIN }).data;
}

/**
 * The code as a PNG file, black on white, or `null` if the browser cannot draw it.
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/HTMLCanvasElement/toBlob
 */
export function qrPng(
  text: string,
  createCanvas: () => HTMLCanvasElement = () => document.createElement("canvas"),
): Promise<File | null> {
  const modules = qrModules(text);
  const canvas = createCanvas();
  canvas.width = canvas.height = modules.length * MODULE_PIXELS;
  const context = canvas.getContext("2d");
  if (context === null) {
    return Promise.resolve(null);
  }
  context.fillStyle = "#fff";
  context.fillRect(0, 0, canvas.width, canvas.height);
  context.fillStyle = "#000";
  modules.forEach((row, y) =>
    row.forEach((dark, x) => {
      if (dark) {
        context.fillRect(x * MODULE_PIXELS, y * MODULE_PIXELS, MODULE_PIXELS, MODULE_PIXELS);
      }
    }),
  );
  return new Promise((resolve) => {
    canvas.toBlob((blob) => {
      resolve(blob === null ? null : new File([blob], "marmotte.png", { type: "image/png" }));
    }, "image/png");
  });
}
