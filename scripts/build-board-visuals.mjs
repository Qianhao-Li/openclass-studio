import { build } from "esbuild";
import { readFile, writeFile } from "node:fs/promises";
import { createRequire } from "node:module";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const root = new URL("../", import.meta.url);
const require = createRequire(new URL("../package.json", import.meta.url));
await build({
  stdin: { contents: 'export * from "three"; export { OrbitControls } from "three/addons/controls/OrbitControls.js";', resolveDir: fileURLToPath(root) },
  outfile: ".cache/interactive-visuals/three.js", bundle: true, minify: true,
  format: "iife", globalName: "OpenClassThree", target: "es2020", legalComments: "inline",
});

const screenshot = resolve(dirname(require.resolve("modern-screenshot")), "..");
const captureNotice = await readFile(resolve(screenshot, "LICENSE"), "utf8");
await build({
  banner: { js: "/*! modern-screenshot\n" + captureNotice + "\n*/" },
  absWorkingDir: fileURLToPath(root),
  entryPoints: ["packages/studio-ui/src/components/board-visuals/capture-frame.ts"],
  outfile: ".cache/interactive-visuals/reading-capture.js",
  bundle: true,
  minify: true,
  format: "iife",
  target: "es2020",
  legalComments: "inline",
});

const jsxgraph = resolve(dirname(require.resolve("jsxgraph")), "..");
const notice = await readFile(resolve(jsxgraph, "LICENSE.MIT"), "utf8");
const runtime = await readFile(resolve(jsxgraph, "distrib/jsxgraphcore.js"), "utf8");
await writeFile(new URL(".cache/interactive-visuals/jsxgraph.js", root), "/*! JSXGraph\n" + notice + "\n*/\n" + runtime);

for (const engine of ["markmap", "mermaid", "echarts", "activity"]) {
  await build({
    stdin: {
      contents: `import {start} from "./source-figure-runtime"; import Figure from "./${engine}"; start(Figure);`,
      resolveDir: fileURLToPath(new URL("packages/studio-ui/src/components/board-visuals", root)),
      loader: "tsx",
    },
    outfile: fileURLToPath(new URL(`.cache/interactive-visuals/components/${engine}.js`, root)),
    bundle: true, minify: true, jsx: "automatic", format: "iife", target: "es2022",
    define: { "process.env.NODE_ENV": '"production"' }, legalComments: "inline",
  });
}
// Local authors and the Web editor exchange the same OC component tree in RIDOC.
const board = fileURLToPath(new URL("packages/studio-ui/src/components/board-visuals", root));
const out = fileURLToPath(new URL(".cache/interactive-visuals/components", root));
const { buildBoardAgent } = await import("./build-board-agent.mjs");
await buildBoardAgent(board, out);
await build({
  stdin: {
    contents: 'import {start} from "./source-figure-runtime"; import {Composition} from "./composition/renderer"; start(({spec})=><Composition document={spec.payload} description={spec.description} media={spec.media}/>);',
    resolveDir: board, loader: "tsx",
  },
  outfile: resolve(out, "json-render.js"),
  bundle: true, minify: true, jsx: "automatic", format: "iife", target: "es2022",
  define: { "process.env.NODE_ENV": '"production"' }, legalComments: "inline",
  plugins: [{
    name: "offline-math-fonts",
    setup(builder) {
      builder.onLoad({filter:/katex[\\/]dist[\\/]katex\.css$/}, async ({path}) => ({
        contents:(await readFile(path,"utf8")).replace(/(src: url\([^)]*\.woff2\) format\("woff2"\)),.*;/g, "$1;"),
        loader:"css", resolveDir:dirname(path)
      }));
    },
  }],
  loader: {".woff2":"dataurl",".woff":"dataurl",".ttf":"dataurl"},
});
