import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { readFileSync } from "node:fs";

type Page = { url: string; content?: string; error?: string };

// A directory is a set of bookmarks, never a price feed or a product whitelist.
// Pi picks the entry and markets. The web plugin owns the actual page reads.
function registerSources(pi: ExtensionAPI, file: string) {
  const { markets, models } = JSON.parse(readFileSync(file, "utf8"));
  pi.registerTool({
    name: "open_sources",
    label: "打开比价来源",
    description: "从 compare-gpu-prices 书签并行打开商品原页，返回本次抓取正文。书签只提供线索，可能失效或规格不符。可随时另用 web_search 搜索其他型号和来源。",
    exposure: "model-only",
    parameters: {
      type: "object",
      properties: {
        model: { type: "string", enum: Object.keys(models) },
        markets: { type: "array", items: { type: "string", enum: Object.keys(markets) },
          description: JSON.stringify(markets) + "，省略则读取该书签所有市场。" },
      },
      required: ["model"],
    },
    async execute(_id, { model, markets: selected }, signal, _update, ctx) {
      const { routes, ...product } = models[model];
      const entries = (selected ?? Object.keys(routes)).flatMap((key: string) =>
        routes[key] ? [{ market: markets[key], ...routes[key] }] : []);
      const urls = [...new Set(entries.map((entry: Page) => entry.url))];
      const info = { type: "text" as const, text: JSON.stringify({ product, bookmarks: entries }) };
      if (!urls.length) return { content: [info], details: {} };
      const pages = await ctx.executeTool("fetch_content", { urls }, { signal });
      if (pages.isError) throw new Error("fetch_content failed");
      return { content: [info, ...pages.result.content], details: { urls } };
    },
  });
}

export default function research(pi: ExtensionAPI) {
  if (process.env.SUPPLY_SOURCE_LIBRARY) registerSources(pi, process.env.SUPPLY_SOURCE_LIBRARY);
  const schema = process.env.SUPPLY_RESULT_SCHEMA;
  if (schema) {
    const remaining = new Set<string>(JSON.parse(process.env.SUPPLY_REGIONS ?? "[]"));
    const news = process.env.SUPPLY_NEWS === "1";
    pi.registerTool({
      name: "submit_result",
      label: "提交调查结果",
      description: news
        ? "可以分批提交已核实的文章。待继续调查时 more=true，完成指定范围后 more=false。已提交的文章会保留。"
        : remaining.size
        ? "可随时提交已完成的一个或多个区域，随后继续调查其余区域。同一区域再次提交时更新结果。"
        : "调查完成时调用此工具提交结构化结果。提交成功后无需在回复中重写数据。",
      parameters: JSON.parse(schema),
      exposure: "model-only",
      async execute(_id, input) {
        for (const row of input.regions ?? []) remaining.delete(row.region_id);
        const text = news && input.more
          ? "已保存本批。请继续处理剩余线索，完成后提交 more=false。"
          : remaining.size
          ? "已保存。剩余区域 " + [...remaining].join(", ")
          : "结果已收到。结束本次调查。";
        return { content: [{ type: "text", text }], details: { submitted: true } };
      },
    });
  }

  // Public network tools only. pi-web-access handles DNS and redirect safety.
  pi.on("tool_call", (event) => {
    if (["web_search", "source_check"].includes(event.toolName) && event.input.proxy) {
      return { block: true, reason: "Use the configured public search connection." };
    }
    if (event.toolName !== "fetch_content") return;
    const { url, urls, auth, proxy } = event.input;
    const targets = [url, ...(Array.isArray(urls) ? urls : [])].filter(Boolean);
    if (auth || proxy || targets.some((target) => {
      if (typeof target !== "string" || !URL.canParse(target)) return true;
      const parsed = new URL(target);
      return !["http:", "https:"].includes(parsed.protocol) || !!parsed.username || !!parsed.password;
    })) return { block: true, reason: "Only public web pages are available." };
  });

  pi.on("tool_result", (event) => {
    const content = [...event.content];
    const result = event.structuredContent as { urls?: Page[] } | undefined;
    // In a batch the plugin normally shows titles and lengths only. Make the
    // same excerpt of every page visible without one follow-up call per URL.
    if (event.toolName === "fetch_content" && result?.urls && result.urls.length > 1) {
      const size = Math.min(6000, Math.floor(24000 / result.urls.length));
      for (const page of result.urls) {
        if (!page.error && page.content) {
          content.push({ type: "text", text: "\n" + page.url + "\n" + page.content.slice(0, size) });
        }
      }
    }
    const left = Math.ceil((Number(process.env.SUPPLY_DEADLINE_MS) - Date.now()) / 1000);
    if (Number.isFinite(left)) {
      content.push({ type: "text", text: "\n任务剩余 " + left + " 秒，请预留时间提交已有结果。" });
    }
    return { content, structuredContent: event.structuredContent };
  });
}
