import { build } from "esbuild";
import { join } from "node:path";
import { writeFile } from "node:fs/promises";
import { execFileSync } from "node:child_process";

// Keep the agent's field guide and recipe compiler on the exact same OC schemas as the viewer.
export async function buildBoardAgent(base, output) {
  const file = join(output, "oc-author.cjs");
  await build({
    stdin: {
      resolveDir: base,
      loader: "ts",
      contents: `
  import { z } from "zod/v4";
  import { shapes, containers, controls, drawing } from "./composition/catalog";
  import { compose } from "./composition/recipes";
  import { readFileSync } from "node:fs";
  try {
    if (process.argv[2]==="catalog") {
      const definitions=Object.fromEntries(Object.entries(shapes).map(([name,schema])=>["OC"+name,{
        props:z.toJSONSchema(schema,{io:"input",unrepresentable:"any"}),
        container:containers.has(name),control:controls.has(name),drawing:drawing.has(name)
      }]));
      process.stdout.write(JSON.stringify(definitions));
    } else {
      const {payload,title,locale}=JSON.parse(readFileSync(0,"utf8"));
      process.stdout.write(JSON.stringify(compose(payload,title,locale)));
    }
  } catch(error){
    const issue=error instanceof z.ZodError ? error.issues.slice(0,3).map(i=>i.path.join(".")+" "+i.message).join(" / ") : error.message;
    process.stderr.write(String(issue).slice(0,420));process.exitCode=1;
  }`,
    },
    platform: "node",
    target: "es2022",
    bundle: true,
    format: "cjs",
    minify: true,
    outfile: file,
  });
  await writeFile(join(output, "oc-catalog.json"), execFileSync(process.execPath, [file, "catalog"]));
}
