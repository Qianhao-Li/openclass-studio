// A single invocation owns one Pi transcript. The gateway retains the selected
// model, original files, provider credentials, storage rights and cancellation.
import { createInterface } from "node:readline";
import { Agent } from "@earendil-works/pi-agent-core";
import { createAssistantMessageEventStream } from "@earendil-works/pi-ai";
import pkg from "@earendil-works/pi-agent-core/package.json" with { type: "json" };

const input = createInterface({ input: process.stdin, crlfDelay: Infinity });
const rows = input[Symbol.asyncIterator]();
const receive = async () => {
  const row = await rows.next();
  if (row.done) throw new Error("gateway_disconnected");
  return JSON.parse(row.value);
};
const send = value => process.stdout.write(JSON.stringify(value) + "\n");
const request = value => { send(value); return receive(); };

async function teach({ tools, model, task, instructions, turns }) {
  const names = new Set(tools.map(t => t.name));
  let round = 0;
  let last = 0;
  let finished = false;
  let failure = false;
  const agent = new Agent({
    initialState: {
      systemPrompt: instructions,
      model,
      tools: tools.map(tool => ({
        ...tool,
        // Pi can dispatch independent lookups together. One stateful tool orders the whole batch.
        executionMode: /^(read_|find_|inspect_|calculate$)/.test(tool.name) ? "parallel" : "sequential",
        async execute(id, args) {
          if (finished || failure) throw new Error("closed");
          const reply = await request({ type: "tool", name: tool.name, args, id });
          finished = reply.closed;
          return {
            content: [{ type: "text", text: JSON.stringify(reply.observation) }],
            details: reply.observation,
            // Pi stops when every result requests termination. Only the last call
            // decides whether a further model turn is needed.
            terminate: reply.more || finished || round >= turns,
          };
        },
      })),
    },
    streamFn: async (selected, context) => {
      if (finished || failure || round >= turns) throw new Error("turn_budget");
      const observations = [];
      for (const item of context.messages.slice(last)) {
        if (item.role !== "toolResult") continue;
        // Pi's schema error can include raw arguments. Never echo those back.
        if (item.isError) {
          const known = names.has(item.toolName);
          observations.push({ tool: known ? item.toolName : "unknown",
            result: { error: known ? "invalid_arguments" : "unavailable_tool" } });
        } else observations.push(item.details ?? JSON.parse(item.content[0].text));
      }
      last = context.messages.length;
      const calls = await request({ type: "model", round: ++round, observations });
      const stream = createAssistantMessageEventStream();
      const message = {
        role: "assistant", api: selected.api, provider: selected.provider, model: selected.id,
        content: calls.map(({ name, args }, i) => ({
          type: "toolCall", name, id: "turn_" + round + "_" + i, arguments: args,
        })),
        stopReason: "toolUse", timestamp: Date.now(),
      };
      stream.push({ type: "start", partial: message });
      stream.push({ type: "done", reason: "toolUse", message });
      stream.end();
      return stream;
    },
  });
  agent.subscribe(event => {
    if (event.type === "tool_execution_end" && event.isError && round >= turns) failure = true;
  });
  await agent.prompt(task);
  if (agent.state.errorMessage && !failure && !finished && round < turns) throw new Error("agent_failed");
  send({ type: "end", version: pkg.version, round, finished });
}
try {
  await teach(await receive());
} catch {
  send({ type: "failed" });
  process.exitCode = 1;
} finally {
  input.close();
  process.stdin.destroy();
}
