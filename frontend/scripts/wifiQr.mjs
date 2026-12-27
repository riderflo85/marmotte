// Draws in the terminal the QR code of the setup Wi-Fi, from the JSON of `create_setup_wifi --json` on the standard
// input (`just setup-wifi`). The input holds the password: it is never repeated in an error.
import { renderUnicodeCompact } from "uqr";

// The same address as `SETUP_ORIGIN` of the back.
const PAGE = "http://10.42.0.1";

// In the text of a Wi-Fi QR code, these signs are preceded by a backslash.
const escape = (value) => value.replace(/[\\;,:"]/g, "\\$&");

let input = "";
for await (const chunk of process.stdin.setEncoding("utf8")) input += chunk;

let wifi;
try {
  wifi = JSON.parse(input);
} catch {
  // Its message would quote the input.
}
const { ssid, password } = wifi ?? {};

if (typeof ssid !== "string" || typeof password !== "string" || !ssid || !password) {
  console.error("No setup Wi-Fi was received: no QR code.");
  process.exitCode = 1;
} else {
  console.log(renderUnicodeCompact(`WIFI:T:WPA;S:${escape(ssid)};P:${escape(password)};;`));
  console.log("Setup Wi-Fi, its password shown only now, to write down:");
  console.log(`Network: ${ssid}\nPassword: ${password}\nPage: ${PAGE}`);
}
