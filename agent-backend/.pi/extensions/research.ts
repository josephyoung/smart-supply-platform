import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { readFileSync, writeFileSync } from "node:fs";
import { pagePreview, pageView } from "../../pi-runtime/page-view.mjs";

type Page = { url: string; content?: string; status?: number; error?: string };

function readError(page: Page) {
  if (page.error) return page.error;
  if (page.status && (page.status < 200 || page.status >= 300)) return "HTTP " + page.status;
}

type SearchData = {
  responseId: string;
  fetchId?: string;
  queries: {
    query: string;
    provider?: string;
    providers?: string[];
    error?: string;
    results: { title: string; url: string; snippet?: string }[];
  }[];
};

// The plugin's inline summary can end mid-query, before later markets or even
// the first list of URLs. Keep the full plugin response for codemode and paging.
// Pi chooses which references to read. Search snippets never become page receipts.
function registerResultLinks(pi: ExtensionAPI) {
  const cache = process.env.SUPPLY_PAGE_REFS;
  const saved: Record<string, string> = cache ? JSON.parse(readFileSync(cache, "utf8")) : {};
  const links = new Map(Object.entries(saved));
  const refs = new Map([...links].map(([ref,url]) => [url,ref]));
  let next = [...links.keys()].filter(key => key.startsWith("r")).length;
  function resolve(requested: string[]) {
    const urls = [...new Set(requested.flatMap(ref => links.has(ref) ? [links.get(ref)!] : []))];
    const missing = requested.filter(ref => !links.has(ref));
    return { urls, missing };
  }
  pi.registerTool({
    name: "open_results",
    label: "打开搜索结果",
    description: "按 Skill 中的 s 编号或 web_search 返回的编号并行打开所选原页，返回原始 URL 与正文。可以跨查询组合。",
    exposure: "model-only",
    parameters: {
      type: "object",
      properties: { refs: { type: "array", items: { type: "string" }, minItems: 1 } },
      required: ["refs"],
    },
    async execute(_id, { refs: requested }, signal, _update, ctx) {
      const {urls, missing} = resolve(requested);
      if (!urls.length) throw new Error("未知网页编号，请核对编号或用 fetch_content 打开原网址。");
      const pages = await ctx.executeTool("fetch_content", { urls }, { signal });
      const note = { type: "text" as const, text: JSON.stringify({ urls, missing }) };
      return { content: [note, ...pages.result.content], details: { urls, missing } };
    },
  });
  function summarize(data: SearchData) {
    const seen = new Set<string>();
    const count = data.queries.reduce((n, q) => n + (q.results?.length ?? 0), 0);
    const excerpt = Math.max(0, Math.min(150, Math.floor(12000 / count) - 100));
    const lines = [JSON.stringify({ responseId: data.responseId, fetchId: data.fetchId })];
    for (const [index, query] of data.queries.entries()) {
      const via = query.providers?.join(",") || query.provider;
      lines.push(`queryIndex=${index} ${query.query}` + (via ? " [" + via + "]" : ""));
      if (query.error) lines.push("本次搜索未完成");
      for (const hit of query.results ?? []) {
        if (!URL.canParse(hit.url)) continue;
        let ref = refs.get(hit.url);
        if (!ref) {
          ref = "r" + (++next);
          refs.set(hit.url, ref);
          links.set(ref, hit.url);
        }
        if (seen.has(hit.url)) {
          lines.push("[" + ref + "]");
          continue;
        }
        seen.add(hit.url);
        const snippet = hit.snippet?.replace(/\s+/g, " ").slice(0, excerpt) ?? "";
        lines.push(`[${ref}] ${new URL(hit.url).host} ${hit.title?.slice(0, 100) ?? ""} ${snippet}`);
      }
    }
    if (cache) writeFileSync(cache, JSON.stringify(Object.fromEntries(links)));
    return lines.join("\n");
  }
  return {resolve, summarize};
}

// Acknowledgements return the text around each citation for Pi to inspect.
// They have no knowledge of the domain, vendor, price or article.
function citations(input: unknown, pages: Map<string, string>) {
  const refs: { url: string; read: boolean; excerpt: string | null }[] = [];
  function visit(value: unknown) {
    if (value === null || typeof value !== "object") return;
    const { url, evidence } = value as { url?: unknown; evidence?: unknown };
    if (typeof url === "string" && typeof evidence === "string" && evidence) {
      const page = (pages.get(url) ?? "").replace(/\s+/g, " ");
      const needle = evidence.replace(/\s+/g, " ").trim();
      const start = needle ? page.indexOf(needle) : -1;
      refs.push({ url, read: pages.has(url), excerpt: start < 0 ? null : page.slice(Math.max(0, start - 200), start + needle.length + 200) });
    }
    for (const child of Object.values(value)) visit(child);
  }
  visit(input);
  return refs;
}

export default function research(pi: ExtensionAPI) {
  let remaining = Number(process.env.SUPPLY_TOKEN_BUDGET);
  if (remaining > 0) {
    // Let the current turn finish its tools (including submit_result). Never
    // launch a further request once the reported spend reaches the budget.
    pi.on("turn_end", (event, ctx) => {
      if (event.message.role !== "assistant") return;
      const u = event.message.usage;
      if (!u) return;
      remaining -= u.totalTokens || ((u.input ?? 0) + (u.output ?? 0) + (u.cacheRead ?? 0) + (u.cacheWrite ?? 0));
      if (remaining <= 0) ctx.abort();
    });
  }
  const resources = process.env.SUPPLY_RESOURCES;
  if (resources) {
    // A task-local dictionary, never a file path taken from the model.
    const data = new Map<string, unknown[]>(Object.entries(JSON.parse(readFileSync(resources, "utf8"))));
    pi.registerTool({
      name: "read_context",
      label: "查阅本次资料",
      description: "按任务中的 resource 或 library 名称分页读取资料。find 是可选的字面检索词。资料只作线索。",
      exposure: "model-only",
      parameters: {
        type: "object",
        properties: {
          resource: { type: "string" },
          find: { type: "string" },
          offset: { type: "integer", minimum: 0 },
          limit: { type: "integer", minimum: 1 },
        },
        required: ["resource"],
      },
      async execute(_id, { resource, find, offset = 0, limit = 10 }) {
        const rows = data.get(resource);
        if (!rows) throw new Error("该资料未随本次任务提供");
        const matches = find ? rows.filter(row => JSON.stringify(row).toLowerCase().includes(find.toLowerCase())) : rows;
        const page = { resource, total: matches.length, offset, items: matches.slice(offset, offset + limit) };
        return { content: [{type:"text", text: JSON.stringify(page)}], details: {resource, offset} };
      },
    });
  }
  const resultLinks = registerResultLinks(pi);
  pi.registerTool({
    name: "read_pages",
    label: "读取网页正文与元数据",
    description: "用 urls 或 refs 并行读网页和订阅源。truncated 时用 get_search_content 定位原文，或指定 detailed 读取完整视图。",
    exposure: "model-only",
    parameters: {
      type: "object",
      properties: {
        detailed: { type: "boolean" },
        urls: { type: "array", items: { type: "string" }, minItems: 1 },
        refs: { type: "array", items: { type: "string" }, minItems: 1 },
      },
    },
    async execute(_id, input, signal, _update, ctx) {
      const chosen = resultLinks.resolve(input.refs ?? []);
      const urls = [...new Set<string>([...(input.urls ?? []), ...chosen.urls])];
      if (!urls.length) throw new Error("请提供网页编号或原网址。");
      const pages = await ctx.executeTool("fetch_content", { urls, mode: "raw" }, { signal });
      const items: Page[] = pages.result.structuredContent?.urls ?? [];
      if (!items.length) return {content: pages.result.content, details: { urls }};
      const size = Math.min(10000, Math.floor(30000 / items.length));
      const views = items.map(page => {
        const error = readError(page);
        if (error) return { url: page.url, error };
        let value: unknown = { url: page.url, text: page.content?.slice(0, size) };
        if (page.content && /<(html|head|body|article|rss|feed|rdf:RDF)\b/i.test(page.content)) {
          try { value = pageView(page.url, page.content, size); }
          catch { /* Preserve the raw excerpt for malformed HTML. */ }
        }
        return value;
      });
      const responseId = pages.result.structuredContent?.responseId;
      const budget = Math.max(3800, Math.min(7200, Math.floor(22000 / items.length)));
      const content = views.map((view, urlIndex) => {
        const inline = input.detailed || !responseId ? view : pagePreview(view, budget);
        return {type: "text" as const, text: JSON.stringify({responseId, urlIndex, ...inline as object})};
      });
      if (chosen.missing.length) content.push({type:"text",text: JSON.stringify({ missing: chosen.missing })});
      return { content, structuredContent: { views, responseId }, details: { urls, responseId } };
    },
  });
  const defaults: string[] = JSON.parse(process.env.SUPPLY_WEB_PROVIDERS ?? "[]");
  const pages = new Map<string, string>();
  const failed = new Set<string>();
  // Follow-up turns start a fresh CLI process in the same isolated session.
  if (process.env.SUPPLY_READ_URLS) {
    const urls: string[] = JSON.parse(readFileSync(process.env.SUPPLY_READ_URLS, "utf8"));
    for (const url of urls) pages.set(url, "");
  }
  function remember(url: string, text: string) {
    const previous = pages.get(url);
    if (!previous) pages.set(url, text);
    else if (!previous.includes(text)) pages.set(url, previous + "\n" + text);
  }
  const schema = process.env.SUPPLY_RESULT_SCHEMA;
  if (schema) {
    // Optional checkpoint keys are supplied by the active response contract.
    const batch = process.env.SUPPLY_RESULT_KEYS && JSON.parse(process.env.SUPPLY_RESULT_KEYS);
    const pending = new Set<string>(batch?.expected ?? []);
    const contract = JSON.parse(schema);
    contract.properties = {...contract.properties, final: {type:"boolean"}};
    pi.registerTool({
      name: "submit_result",
      label: "提交调查结果",
      description: "按接口结构提交本批结果。可以分批提交或更正，收到回执后根据当前 Skill 判断是否还需继续。",
      parameters: contract,
      exposure: "model-only",
      async execute(_id, input) {
        if (batch) {
          for (const row of input[batch.collection] ?? []) pending.delete(row[batch.key]);
        }
        const refs = citations(input, pages);
        const text = JSON.stringify({
          submitted: true, pending: batch ? [...pending] : undefined, citations: refs,
          read_urls: refs.some(ref => !ref.read) ? [...pages.keys()] : undefined,
          review: process.env.SUPPLY_SKILL_FEEDBACK || undefined,
        });
        // Pi selects its last submission. Leave incomplete batches open.
        const terminate = input.final === true && pending.size === 0;
        return { content: [{ type: "text", text }], details: { submitted: true }, terminate };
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
    let structuredContent = event.structuredContent;
    const result = event.structuredContent as { urls?: Page[] } | undefined;
    if (event.toolName === "web_search") {
      const data = event.structuredContent as SearchData | undefined;
      if (data?.queries?.some(q => q.results?.some(hit => URL.canParse(hit.url)))) {
        // The original plugin payload remains available through get_search_content.
        content.length = 0;
        content.push({ type: "text", text: resultLinks.summarize(data) });
      }
      // pi-web-access can succeed with only one of the requested indexes.
      // Keep partial coverage visible to Pi even when the answer was truncated.
      const chosen = event.input?.provider;
      const requested = typeof chosen === "string" && chosen.includes(",")
        ? chosen.split(",").map(p => p.trim())
        : chosen && chosen !== "auto" ? chosen : defaults;
      if (data?.queries?.length && Array.isArray(requested) && requested.length) {
        // A provider succeeding on one query does not cover its siblings.
        const byQuery = new Map<string, Set<string>>();
        for (const q of data.queries) {
          const returned = byQuery.get(q.query) ?? new Set<string>();
          if (!q.error) for (const p of q.providers ?? (q.provider ? [q.provider] : [])) returned.add(p);
          byQuery.set(q.query, returned);
        }
        const missing = requested.filter(p => [...byQuery.values()].some(group => !group.has(p)));
        if (missing.length) {
          content.push({ type: "text", text: "本次未返回结果的检索渠道：" + missing.join(", ") });
          structuredContent = { ...data, unreturnedProviders: missing };
        }
      }
    }
    if (event.toolName === "fetch_content") {
      for (const page of result?.urls ?? []) {
        if (page.status && (page.status < 200 || page.status >= 300)) failed.add(page.url);
        if (page.content && !readError(page)) remember(page.url, page.content);
      }
    }
    if (event.toolName === "read_pages") {
      const views = (event.structuredContent as { views?: {url: string; text?: string; error?: string}[] })?.views;
      for (const view of views ?? []) {
        if (view.text && !view.error) remember(view.url, view.text);
      }
    }
    if (event.toolName === "source_check") {
      const artifact = (event.details as { artifact?: {
        sources?: { url: string; fetched: boolean }[];
        passages?: { source_url: string; extraction_span?: unknown; text: string }[];
      } } | undefined)?.artifact;
      const fetched = new Set(artifact?.sources?.filter(s => s.fetched).map(s => s.url));
      for (const part of artifact?.passages ?? []) {
        if (fetched.has(part.source_url) && part.extraction_span && part.text) remember(part.source_url, part.text);
      }
    }
    if (event.toolName === "get_search_content" && !event.isError) {
      const details = event.details as { url?: string; error?: string; contentLength?: number } | undefined;
      const url = details?.url;
      if (url && details?.contentLength && !details.error && (!failed.has(url) || pages.has(url))) {
        for (const part of content) {
          if (part.type !== "text") continue;
          const text = part.text.split("\n\n").slice(1).join("\n\n").split("\n\n---\nShowing chars ")[0];
          if (text) remember(url, text);
        }
      }
    }
    // In a batch the plugin normally shows titles and lengths only. Make the
    // same excerpt of every page visible without one follow-up call per URL.
    if (event.toolName === "fetch_content" && result?.urls && result.urls.length > 1) {
      const size = Math.min(3800, Math.floor(15000 / result.urls.length));
      const printed = content.map(part => part.type === "text" ? part.text : "").join("\n");
      for (const page of result.urls) {
        if (!readError(page) && page.content) {
          const preview = page.content.slice(0, size);
          if (!printed.includes(preview)) content.push({ type: "text", text: "\n" + page.url + "\n" + preview });
        }
      }
    }
    const left = Math.ceil((Number(process.env.SUPPLY_DEADLINE_MS) - Date.now()) / 1000);
    if (Number.isFinite(left)) {
      content.push({ type: "text", text: "\n任务剩余 " + left + " 秒，请预留时间提交已有结果。" });
    }
    return { content, structuredContent };
  });
}
