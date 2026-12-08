import { copyFile, mkdir, readdir } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import path from "node:path";
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const dest = path.join(root, "public", "ocr");
await mkdir(dest, { recursive: true });
await copyFile(path.join(root, "node_modules/tesseract.js/dist/worker.min.js"), path.join(dest, "worker.min.js"));
const core = path.join(root, "node_modules/tesseract.js-core");
for (const name of await readdir(core)) {
  if (/\.wasm(?:\.js)?$/.test(name)) await copyFile(path.join(core, name), path.join(dest, name));
}
await copyFile(path.join(root, "node_modules/@tesseract.js-data/eng/4.0.0/eng.traineddata.gz"), path.join(dest, "eng.traineddata.gz"));
console.log("Local OCR worker, WebAssembly, and English model ready.");
