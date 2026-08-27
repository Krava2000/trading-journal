// Rasterizes app/icon.svg into the PNG icon set for the PWA manifest +
// apple-touch-icon. Rerun after changing icon.svg:  node scripts/generate-icons.mjs
import sharp from "sharp";
import { readFileSync } from "node:fs";

const svg = readFileSync(new URL("../app/icon.svg", import.meta.url));

// Plain icons — transparent-corner rounded square straight from the SVG.
await sharp(svg, { density: 300 }).resize(192, 192).png().toFile("public/icon-192.png");
await sharp(svg, { density: 300 }).resize(512, 512).png().toFile("public/icon-512.png");
await sharp(svg, { density: 300 }).resize(180, 180).png().toFile("app/apple-icon.png");

// Maskable: the safe zone is the inner 80% circle, so render the logo at 80%
// on a full-bleed background matching the icon's gradient start color.
const inner = await sharp(svg, { density: 300 }).resize(410, 410).png().toBuffer();
await sharp({ create: { width: 512, height: 512, channels: 4, background: "#4338ca" } })
  .composite([{ input: inner, gravity: "centre" }])
  .png()
  .toFile("public/icon-maskable-512.png");

console.log("icons generated");
