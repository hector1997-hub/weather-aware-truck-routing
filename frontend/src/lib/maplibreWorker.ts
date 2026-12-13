import * as maplibregl from "maplibre-gl";
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?url";

// maplibre-gl 6 locates its web worker relative to its own module URL, which breaks once Vite
// pre-bundles or hashes the library, so we point it at the worker file explicitly.
if (import.meta.env.DEV) {
  // The dev server rewrites the worker module (it injects its HMR client), which stops the worker
  // from rendering. Load the untouched source and run it from a blob instead.
  const { default: source } = await import("maplibre-gl/dist/maplibre-gl-worker.mjs?raw");
  maplibregl.setWorkerUrl(URL.createObjectURL(new Blob([source], { type: "text/javascript" })));
} else {
  maplibregl.setWorkerUrl(workerUrl);
}

export { maplibregl };
