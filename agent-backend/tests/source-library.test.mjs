// Run with node --experimental-strip-types --test tests/source-library.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";
import research from "../.pi/extensions/research.ts";

test("Pi can open a selected market, read the nested web result and submit incrementally", async () => {
  process.env.SUPPLY_SOURCE_LIBRARY = fileURLToPath(
    new URL("../.pi/skills/gpu-reference-price/references/routes.json", import.meta.url)
  );
  process.env.SUPPLY_RESULT_SCHEMA = '{"type":"object"}';
  process.env.SUPPLY_REGIONS = '["NORTH_AMERICA","EUROPE"]';
  const tools = {};
  research({ registerTool(tool) { tools[tool.name] = tool; }, on() {} });
  const ctx = {
    async executeTool(name, { urls }) {
      assert.equal(name, "fetch_content");
      assert.equal(urls.length, 1);
      assert.equal(new URL(urls[0]).hostname, "smicro.eu");
      return { isError: false, result: { content: [{ type: "text", text: "fresh page" }] } };
    },
  };
  const request = { model: "gh200", markets: ["EUROPE"] };
  const response = await tools.open_sources.execute("1", request, undefined, undefined, ctx);
  assert.equal(response.content.at(-1).text, "fresh page");
  const submit = (region_id) => tools.submit_result.execute("2", { regions: [{ region_id }] });
  assert.match((await submit("EUROPE")).content[0].text, /NORTH_AMERICA/);
  assert.doesNotMatch((await submit("NORTH_AMERICA")).content[0].text, /剩余区域/);
});
