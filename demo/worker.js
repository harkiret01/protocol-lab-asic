/* The repository's Python modules handle assembly, proof and replay. */
let entry;

self.addEventListener("message", async ({ data }) => {
  if (data.type === "load") {
    try {
      const cdn = `https://cdn.jsdelivr.net/pyodide/v${data.version}/full/`;
      importScripts(cdn + "pyodide.js");
      const python = await loadPyodide({ indexURL: cdn });
      python.FS.mkdir("/demo");
      python.FS.mkdir("/demo/contracts");
      python.FS.mkdir("/demo/programs");
      await Promise.all(data.files.map(async (name) => {
        const response = await fetch(name);
        if (!response.ok) throw new Error(`Missing demo file ${name}`);
        python.FS.writeFile(`/demo/${name}`, new Uint8Array(await response.arrayBuffer()));
      }));
      python.runPython("import sys\nsys.path.insert(0, '/demo')\nfrom prove_demo import run");
      entry = python.globals.get("run");
      self.postMessage({ type: "ready" });
    } catch (error) {
      self.postMessage({ type: "load-error", reason: String(error) });
    }
    return;
  }

  try {
    const result = JSON.parse(entry(data.example, data.source));
    self.postMessage({ type: "result", result });
  } catch (error) {
    self.postMessage({ type: "run-error", reason: String(error) });
  }
});
