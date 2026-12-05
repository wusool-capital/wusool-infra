// Prints the LAND_MASK string in public/sign-in/globe.js: land as 1-degree cells, rows from 90N, one bit per cell, base64.
// Input: Natural Earth 50m land GeoJSON (public domain), e.g. node scripts/build-land-mask.mjs ne_50m_land.geojson
import { readFileSync } from "node:fs";

const W = 360;
const H = 180;
const { features } = JSON.parse(readFileSync(process.argv[2], "utf8"));
const rings = features.flatMap(({ geometry }) =>
  (geometry.type === "MultiPolygon" ? geometry.coordinates : [geometry.coordinates]).flat(),
);
const bits = new Uint8Array(Math.ceil((W * H) / 8));
for (let row = 0; row < H; row++) {
  const lat = 90 - (row + 0.5);
  // Even-odd scanline: holes and lakes come out right without a polygon library.
  const xs = [];
  for (const ring of rings) {
    for (let i = 0; i + 1 < ring.length; i++) {
      const [x1, y1] = ring[i];
      const [x2, y2] = ring[i + 1];
      if (y1 > lat !== y2 > lat) xs.push(x1 + ((lat - y1) * (x2 - x1)) / (y2 - y1));
    }
  }
  xs.sort((a, b) => a - b);
  for (let k = 0; k + 1 < xs.length; k += 2) {
    const from = Math.max(0, Math.round(xs[k] + 180));
    const to = Math.min(W, Math.round(xs[k + 1] + 180));
    for (let col = from; col < to; col++) {
      const i = row * W + col;
      bits[i >> 3] |= 1 << (i & 7);
    }
  }
}
process.stdout.write(Buffer.from(bits).toString("base64"));
