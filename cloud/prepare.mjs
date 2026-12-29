import { copyFileSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { basename } from "node:path";
import { gunzipSync } from "node:zlib";

const dest = "web/dist/runtime/";
const modules = "playground/node_modules/";
mkdirSync(dest, {recursive: true});
for (const name of ["tesseract.js/dist/tesseract.min.js", "tesseract.js/dist/worker.min.js",
  "tesseract.js-core/tesseract-core-lstm.wasm.js"]) {
  copyFileSync(modules + name, dest + basename(name));
}
for (const lang of ["fas","eng"]) {
  const file = lang+".traineddata";
  writeFileSync(dest+file, gunzipSync(readFileSync(modules+"@tesseract.js-data/"+lang+"/4.0.0_best_int/"+file+".gz")));
}
for (const lib of ["tesseract.js", "tesseract.js-core"]) {
  copyFileSync(modules+lib+(lib === "tesseract.js" ? "/LICENSE.md" : "/LICENSE"), dest+lib+"-LICENSE.txt");
}
const html = "web/dist/index.html";
writeFileSync(html, readFileSync(html, "utf8").replace("</head>", '<script defer src="/runtime/tesseract.min.js"></script></head>'));
