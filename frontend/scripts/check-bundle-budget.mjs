import { existsSync, readFileSync, statSync } from "node:fs";
import { gzipSync } from "node:zlib";
import { join } from "node:path";

const root = process.cwd();
const budget = JSON.parse(readFileSync(join(root, "performance-budgets.json"), "utf8"));
const manifestPath = join(root, ".next", "build-manifest.json");
const appManifestPath = join(root, ".next", "app-build-manifest.json");

if (!existsSync(manifestPath) && !existsSync(appManifestPath)) {
  console.warn("Bundle budget skipped: Next build manifests are unavailable.");
  process.exit(0);
}

const manifest = existsSync(manifestPath)
  ? JSON.parse(readFileSync(manifestPath, "utf8"))
  : {};
const appManifest = existsSync(appManifestPath)
  ? JSON.parse(readFileSync(appManifestPath, "utf8"))
  : {};
const routeFiles = [
  ...(manifest?.pages?.["/dashboard"] ?? []),
  ...(appManifest?.pages?.["/dashboard/layout"] ?? []),
  ...(appManifest?.pages?.["/dashboard/page"] ?? []),
];
if (!Array.isArray(routeFiles) || routeFiles.length === 0) {
  console.warn("Bundle budget skipped: dashboard route assets were not found.");
  process.exit(0);
}

const javascriptFiles = [
  ...new Set(routeFiles.filter((file) => typeof file === "string" && file.endsWith(".js"))),
];
const assets = javascriptFiles
  .map((file) => join(root, ".next", file))
  .filter(existsSync);

if (assets.length === 0) {
  console.warn("Bundle budget skipped: dashboard JavaScript assets were not found.");
  process.exit(0);
}

const gzipBytes = assets.reduce((total, asset) => {
  if (!statSync(asset).isFile()) return total;
  return total + gzipSync(readFileSync(asset)).byteLength;
}, 0);
const gzipKb = gzipBytes / 1024;
const maxKb = Number(budget.dashboardJsGzipKb);

if (!Number.isFinite(maxKb) || maxKb <= 0) {
  console.warn("Bundle budget skipped: dashboardJsGzipKb is invalid.");
  process.exit(0);
}

console.log(`Dashboard JavaScript gzip: ${gzipKb.toFixed(1)} KB (budget: ${maxKb} KB)`);
if (gzipKb > maxKb) {
  console.error(`Dashboard JavaScript exceeds gzip budget by ${(gzipKb - maxKb).toFixed(1)} KB.`);
  process.exit(1);
}
