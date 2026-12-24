import { loadPyodide } from "./pyodide.mjs";

import stdlib from "./stdlib.mjs";

async function initialize() {
  const indexURL = new URL("./", import.meta.url).href;
  const stdLibURL = URL.createObjectURL(new Blob([Uint8Array.from(atob(stdlib), c => c.charCodeAt(0))]));
  const [py, bundle] = await Promise.all([
    loadPyodide({ indexURL, stdLibURL }),
    fetch(indexURL + "core.json").then(r => r.json()),
  ]);
  URL.revokeObjectURL(stdLibURL);
  await py.loadPackage("pydantic");
  for (const [file, text] of Object.entries(bundle.sources)) {
    py.FS.mkdirTree(file.split("/")[0]);
    py.FS.writeFile(file, text);
  }
  py.runPython(bundle.entry);
  py.globals.set("catalog_json", JSON.stringify(bundle.documents));
  py.runPython("catalog = json.loads(catalog_json)");
  return (input) => {
    py.globals.set("payload_json", JSON.stringify(input));
    return JSON.parse(py.runPython("analyze(payload_json, catalog)"));
  };
}
initialize().then(run => {
  self.onmessage = ({ data }) => {
    try {
      self.postMessage({ result: run(data) });
    } catch {
      self.postMessage({ error: "analysis" });
    }
  };
  self.postMessage({ ready: true });
}).catch(error => {
  console.error("Runtime initialization failed", error.name, error.message);
  self.postMessage({ error: "initialization" });
});
