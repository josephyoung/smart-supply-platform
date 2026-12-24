// Run with node --experimental-strip-types --test tests/web-tools.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import {mkdtempSync, rmdirSync, unlinkSync, writeFileSync} from "node:fs";
import {tmpdir} from "node:os";
import {join} from "node:path";
import research from "../.pi/extensions/research.ts";
import {pageView} from "../pi-runtime/page-view.mjs";

test("a token budget takes effect after tool execution using the provider's counts", () => {
  const before = process.env.SUPPLY_TOKEN_BUDGET;
  try {
    process.env.SUPPLY_TOKEN_BUDGET = "120";
    const events = new Map();
    research({registerTool(){},on(name, fn){ events.set(name,fn); }});
    let stopped = false;
    const turn = usage => events.get("turn_end")({message:{role:"assistant",usage}},{abort(){stopped=true;}});
    turn({totalTokens:100,input:80,output:20});
    assert.equal(stopped, false);
    turn({input:5,cacheRead:10,output:5});
    assert.equal(stopped, true);
  } finally {
    if (before === undefined) delete process.env.SUPPLY_TOKEN_BUDGET;
    else process.env.SUPPLY_TOKEN_BUDGET=before;
  }
});

test("Pi selects a named dataset and can page through literal matches without reading other files", async () => {
  const dir = mkdtempSync(join(tmpdir(), "pi-data-"));
  const file = join(dir, "data.json");
  const before = process.env.SUPPLY_RESOURCES;
  try {
    writeFileSync(file,JSON.stringify({notes:["x","Example A","y","example B"]}));
    process.env.SUPPLY_RESOURCES = file;
    const tools = new Map();
    research({registerTool(tool){ tools.set(tool.name,tool); },on(){}});
    const read = tools.get("read_context");
    const page = await read.execute("a",{resource:"notes",find:"example",offset:1,limit:1});
    assert.deepEqual(JSON.parse(page.content[0].text),{resource:"notes",total:2,offset:1,items:["example B"]});
    await assert.rejects(read.execute("b",{resource:"../data.json"}));
  } finally {
    if (before === undefined) delete process.env.SUPPLY_RESOURCES;
    else process.env.SUPPLY_RESOURCES=before;
    unlinkSync(file);
    rmdirSync(dir);
  }
});

test("feed discovery preserves the different source time fields for Pi", () => {
  const site = "https://press.example/news/";
  const html = '<html><head><link rel="alternate" type="application/rss+xml" title="Articles" href="feed/"></head><body></body></html>';
  assert.deepEqual(pageView(site,html,1000).feeds,[{title:"Articles",href:site+"feed/"}]);
  const xml = '<rss><channel><item><title>Official</title><link>release</link><pubDate>Fri, 18 Dec 2026 17:00:00 +0000</pubDate></item></channel></rss>';
  const rss = pageView(site,xml,1000);
  assert.equal(rss.entries[0].url,site+"release");
  assert.equal(rss.entries[0].pubDate,"Fri, 18 Dec 2026 17:00:00 +0000");
  const atom = '<feed><entry><link rel="alternate" href="/abc"/><title>New release</title><published>2026-12-01</published><updated>2026-12-04</updated></entry></feed>';
  const view=pageView(site,atom,1000);
  assert.equal(view.entries[0].url,"https://press.example/abc");
  assert.equal(view.entries[0].published,"2026-12-01");
  assert.equal(view.entries[0].updated,"2026-12-04");
});

test("localized official links remain attached to the original page without choosing a market", () => {
  const view = pageView("https://seller.example/item", `<html><head>
    <base href="/catalog/"><link rel="canonical" href="device">
    <link rel="alternate" hreflang="fr-CA" href="../fr/item">
    </head><body><a hreflang="zh-Hans" href="/cn/device">简体中文</a></body></html>`, 5000);
  assert.equal(view.canonical, "https://seller.example/catalog/device");
  assert.deepEqual(view.alternates, [
    {lang:"fr-CA",href:"https://seller.example/fr/item"},
    {lang:"zh-Hans",href:"https://seller.example/cn/device"},
  ]);
});

test("a directory shows all entries and separates hidden placeholders from the rendered text", () => {
  const html = '<html><body><main><article><a href="first">First</a></article>'
    + '<article><a href="second">Second</a></article>'
    + '<table><tr><td><div style="color:red;DISPLAY: none !important;">123</div>&#52;&#53;&#54;</td><td>789</td></tr></table>'
    + '<span hidden>invisible</span><p style="visibility: hidden">hidden</p></main></body></html>';
  const view = pageView("https://publisher.example/news/",html,5000);
  assert.deepEqual(view.links.map(a=>a.label),["First","Second"]);
  assert.match(view.text,/456 789/);
  assert.doesNotMatch(view.text,/123|invisible|hidden/);
});

test("Pi selects Skill and search references, including after resuming a turn", async (t) => {
  const dir = mkdtempSync(join(tmpdir(),"supply-test-"));
  const path = join(dir, "page-refs.json");
  t.after(() => { delete process.env.SUPPLY_PAGE_REFS; unlinkSync(path); rmdirSync(dir); });
  process.env.SUPPLY_PAGE_REFS = path;
  const selected = "https://merchant.example/first?p=17&u=2";
  const hit = "https://vendor.example/new";
  writeFileSync(path,JSON.stringify({s1:"https://other.example",s2:selected}));
  const tools = {}, hooks = {};
  const instance = {registerTool(tool) {tools[tool.name]=tool;},on(name,handle) {hooks[name]=handle;}};
  research(instance);
  const summary = hooks.tool_result({toolName:"web_search",content:[],details:{truncated:true},
    structuredContent:{queries:[{query:"any new SKU",results:[{url:selected,title:"original"},{url:hit,title:"new"}]}]}});
  assert.match(summary.content[0].text,/\[s2\].*\[r1\]/s);
  const calls=[];
  const ctx = {async executeTool(name,args) {
    assert.equal(name,"fetch_content");
    calls.push(args);
    return {result:{content:[],structuredContent:{urls:args.urls.map(url=>({url,content:"read"}))}}};
  }};
  await tools.open_results.execute("a",{refs:["s2","r1"]},undefined,undefined,ctx);
  research(instance);
  const page=await tools.read_pages.execute("b",{refs:["r1","s2","absent"]},undefined,undefined,ctx);
  assert.deepEqual(calls,[{urls:[selected,hit]},{urls:[hit,selected],mode:"raw"}]);
  assert.deepEqual(page.details.urls,[hit,selected]);
  assert.deepEqual(JSON.parse(page.content.at(-1).text),{missing:["absent"]});
});

test("receipts distinguish original page extracts, search summaries and HTTP error pages", async (t) => {
  process.env.SUPPLY_RESULT_SCHEMA = '{"type":"object"}';
  t.after(() => { delete process.env.SUPPLY_RESULT_SCHEMA; });
  const tools = {}, hooks = {};
  research({ registerTool(tool) { tools[tool.name] = tool; }, on(key, handle) { hooks[key] = handle; } });
  const urls = ["article", "snippet", "blocked", "paged"].map(name => "https://press.example/" + name);
  hooks.tool_result({toolName:"source_check", content:[], details:{artifact:{
    sources:urls.map(url => ({url, fetched:true})),
    passages:[{source_url:urls[0], extraction_span:[0,6], text:"verified page text"},
      {source_url:urls[1], text:"search summary"}],
  }}});
  hooks.tool_result({toolName:"fetch_content", content:[], structuredContent:{
    urls:[{url:urls[2], status:403, content:"error document"}],
  }});
  for (const url of urls.slice(2)) {
    hooks.tool_result({toolName:"get_search_content", details:{url,contentLength:1000},
      content:[{type:"text",text:"title\n\noriginal paragraph\n\n---\nShowing chars 1-18"}]});
  }
  const items = urls.map((url,i) => ({url, evidence:["verified","search","error","original"][i]}));
  const out = await tools.submit_result.execute("1",{items});
  const {citations} = JSON.parse(out.content[0].text);
  assert.deepEqual(citations.map(c => c.read), [true,false,false,true]);
  assert.equal(citations[3].excerpt, "original paragraph");
  assert.deepEqual(JSON.parse(out.content[0].text).read_urls, [urls[0],urls[3]]);
  const unchanged = await tools.submit_result.execute("2", {items:[{url:urls[3], evidence:"original\n paragraph"}]});
  assert.equal(JSON.parse(unchanged.content[0].text).citations[0].excerpt,"original paragraph");
  assert.equal(JSON.parse(unchanged.content[0].text).read_urls,undefined);
});

test("metadata view retains the cache handle for long documents and skips HTTP errors", async () => {
  const tools = {};
  research({ registerTool(tool) { tools[tool.name] = tool; }, on() {} });
  const urls=["https://press.example/story", "https://press.example/failed"];
  const ctx={async executeTool(){
    return {result:{structuredContent:{responseId:"receipt", urls:[
      {url:urls[0],status:200,content:'<html><head><base href="/news/"></head><body><main>'
         + '<img data-src="image.jpg"><a href="next">other</a>' + "x".repeat(30000) + "</main></body></html>"},
      {url:urls[1],status:429,content:"please retry"}
    ]}}};
  }};
  const response=await tools.read_pages.execute("id",{urls},undefined,undefined,ctx);
  const [story,error]=response.content.map(part=>JSON.parse(part.text));
  assert.equal(story.responseId,"receipt");
  assert.equal(story.urlIndex,0);
  assert.ok(story.text.length < story.length);
  assert.equal(story.images[0].src,"https://press.example/news/image.jpg");
  assert.equal(story.links[0].href,"https://press.example/news/next");
  assert.equal(error.error,"HTTP 429");
  assert.equal(error.text,undefined);
});

test("Pi can read original markup, dates, body and images from one page receipt", async () => {
  const tools = {};
  research({ registerTool(tool) { tools[tool.name] = tool; }, on() {} });
  const urls = ["https://press.example/item", "https://press.example/offline"];
  const markup = `<html><head><title>Source</title>
    <meta property="article:published_time" content="2026-12-01T07:12:00Z">
    <script type="application/ld+json">{"dateModified":"2026-12-19"}</script>
    </head><body><article><time>December 1</time><p>Actual release</p>
    <figure><img src="/original.jpg" alt="Lab"><figcaption>Research</figcaption></figure>
    <script>ignored()</script></article></body></html>`;
  const ctx = { async executeTool(name, args) {
    assert.equal(name,"fetch_content");
    assert.deepEqual(args,{urls,mode:"raw"});
    return {result: {structuredContent:{urls:[{url:urls[0],content:markup},{url:urls[1],error:"timeout"}]}}};
  }};
  const result = await tools.read_pages.execute("test",{urls},undefined,undefined,ctx);
  const [page,failed] = result.content.map(row => JSON.parse(row.text));
  assert.equal(page.title,"Source");
  assert.equal(page.meta[0][1],"2026-12-01T07:12:00Z");
  assert.match(page.structured[0],/dateModified/);
  assert.match(page.text,/Actual release/);
  assert.doesNotMatch(page.text,/ignored/);
  assert.equal(page.images[0].caption,"Research");
  assert.equal(failed.error,"timeout");
});

test("submission is independent of the product catalogue and accepts incremental data", async (t) => {
  process.env.SUPPLY_RESULT_SCHEMA = '{"type":"object"}';
  t.after(() => {delete process.env.SUPPLY_RESULT_SCHEMA;});
  const tools = {};
  research({ registerTool(tool) { tools[tool.name] = tool; }, on() {} });
  assert.equal(tools.open_sources, undefined);
  for (const input of [{ regions: [{region_id: "A"}] }, {items: [{title:"title"}]}, {custom:[1]}]) {
    const out = await tools.submit_result.execute("1",input);
    assert.equal(out.details.submitted, true);
    assert.deepEqual(JSON.parse(out.content[0].text), {submitted:true, citations: []});
  }
});

test("Pi can open arbitrary new product URLs without a model registry or network detour", async () => {
  const tools = {};
  research({ registerTool(tool) { tools[tool.name] = tool; }, on() {} });
  const urls = ["https://new.example/a","https://different.example/b"];
  const ctx = { async executeTool(name, args) {
      assert.equal(name, "fetch_content");
      assert.deepEqual(args.urls, urls);
      return { result: { structuredContent: { urls: urls.map(url => ({url,content: "fresh " + url})) } } };
  }};
  const result = await tools.read_pages.execute("id", {urls}, undefined, undefined, ctx);
  assert.deepEqual(result.structuredContent.views.map(r=>r.url), urls);
  assert.ok(result.structuredContent.views.every(r=>r.text === "fresh " + r.url));
});

test("submission returns the original context to Pi for correction, without choosing a quote", async () => {
  process.env.SUPPLY_RESULT_SCHEMA = '{"type":"object"}';
  const tools = {}, hooks = {};
  research({ registerTool(tool) { tools[tool.name] = tool; }, on(key, handle) { hooks[key] = handle; } });
  const url = "https://merchant.example/new";
  hooks.tool_result({toolName:"fetch_content", content:[], structuredContent:{
    urls:[{url, content:"SKU 123, 32GB, USD 55.00 per unit"}],
  }});
  const r = await tools.submit_result.execute("id", {quote:{url,evidence:"55.00"}});
  assert.equal(r.details.submitted, true);
  assert.match(r.content[0].text, /32GB, USD 55.00 per unit/);
});

test("a checkpoint acknowledges any key and keeps unfinished work in view", async (t) => {
  process.env.SUPPLY_SKILL_FEEDBACK = "review from current skill";
  t.after(() => { delete process.env.SUPPLY_SKILL_FEEDBACK; });
  process.env.SUPPLY_RESULT_KEYS = JSON.stringify({collection:"documents",key:"id",expected:["one","two"]});
  process.env.SUPPLY_RESULT_SCHEMA = '{"type":"object"}';
  t.after(() => { delete process.env.SUPPLY_RESULT_KEYS; delete process.env.SUPPLY_RESULT_SCHEMA; });
  const tools = {};
  research({ registerTool(tool) { tools[tool.name] = tool; }, on() {} });
  const send = async id => JSON.parse((await tools.submit_result.execute("1",{documents:[{id}]})).content[0].text);
  assert.equal((await send("test")).review, "review from current skill");
  assert.deepEqual((await send("unexpected")).pending,["one","two"]);
  assert.deepEqual((await send("two")).pending,["one"]);
  assert.deepEqual((await send("two")).pending,["one"]);
  assert.deepEqual((await send("one")).pending,[]);
});

test("Pi sees missing search channels even when another channel returns hits", (t) => {
  const old = process.env.SUPPLY_WEB_PROVIDERS;
  t.after(() => {
    if (old) process.env.SUPPLY_WEB_PROVIDERS = old;
    else delete process.env.SUPPLY_WEB_PROVIDERS;
  });
  process.env.SUPPLY_WEB_PROVIDERS = JSON.stringify(["keenable", "parallel-mcp"]);
  const hooks = {};
  research({ registerTool() {}, on(key, handle) { hooks[key] = handle; } });
  const data = { queries: [{ query: "model", providers: ["keenable"], results: [{url: "https://a.example/", title:"offer"}] }] };
  const event = { toolName: "web_search", input: {}, content: [], structuredContent: data, details: {truncated:true} };
  const result = hooks.tool_result(event);
  assert.deepEqual(result.structuredContent.unreturnedProviders, ["parallel-mcp"]);
  assert.ok(result.content.some(item => item.text.includes("parallel-mcp")));
  assert.equal(hooks.tool_result({...event, input: {provider:"keenable"}}).structuredContent, data);
  const split = {queries:[
    { query:"first", provider:"keenable", results:[] },
    { query:"first", provider:"parallel-mcp", results:[] },
    { query:"second", providers:["keenable"], results:data.queries[0].results },
  ]};
  const explicit = hooks.tool_result({...event, input:{provider:"keenable,parallel-mcp"}, structuredContent:split});
  assert.deepEqual(explicit.structuredContent.unreturnedProviders,["parallel-mcp"]);
  assert.match(explicit.content[0].text,/second \[keenable\]/);
  split.queries.push({query:"second",provider:"parallel-mcp",results:[]});
  assert.equal(hooks.tool_result({...event,structuredContent:split}).structuredContent,split);
});

test("truncated results retain every query and Pi can open selected references together", async () => {
  const tools = {}, hooks = {};
  research({ registerTool(tool) { tools[tool.name] = tool; }, on(key, handle) { hooks[key] = handle; } });
  const urls = ["https://example.org/a", "https://example.org/b"];
  const data = { responseId: "lookup", queries: urls.map((url, i) => ({
    query: "market-" + i, results: [{ title: "product-" + i, url, snippet: "offer" }]
  })) };
  const original = { toolName: "web_search", structuredContent: data, content: [{type:"text",text:"first only"}] };
  const uncut = hooks.tool_result(original);
  assert.equal(uncut.content.length, 1);
  assert.match(uncut.content[0].text, /r1.*product-0.*r2.*product-1/s);
  const summary = hooks.tool_result({ ...original, details: {truncated: true} });
  assert.equal(summary.structuredContent, data);
  assert.match(summary.content[0].text, /market-0.*r1.*market-1.*r2.*product-1/s);
  const ctx = { async executeTool(name, args) {
    assert.equal(name, "fetch_content");
    assert.deepEqual(args.urls, [urls[1], urls[0]]);
    return { result: { content: [{type:"text",text:"merchant page"}] } };
  }};
  const response = await tools.open_results.execute("id", {refs:["r2","r1","r2","bad"]}, undefined, undefined, ctx);
  assert.deepEqual(response.details.missing, ["bad"]);
  assert.equal(response.content.at(-1).text, "merchant page");
  await assert.rejects(tools.open_results.execute("id", {refs:["bad"]}, undefined, undefined, ctx));
});


test("a compact preview retains original text and can expand the same page", async () => {
  const tools={}, hooks={};
  research({registerTool(t){tools[t.name]=t},on(k,f){hooks[k]=f}});
  const url="https://seller.example/page";
  const body="<html><main><div>Single unit 280.00</div>"+ "word ".repeat(6000)+
    Array.from({length:30},(_,i)=>'<img alt="picture" src="/image'+i+'">').join("")+
    '</main><script type="application/ld+json">{"offers":{"price":"280.00"}}</script></html>';
  const ctx={async executeTool(){return {result:{structuredContent:{responseId:"archive",urls:[{url,content:body}]}}}}};
  const run=(detailed)=>tools.read_pages.execute("t",{urls:[url],detailed},undefined,undefined,ctx);
  const small=await run(false),large=await run(true);
  const brief=JSON.parse(small.content[0].text);
  assert.equal(brief.responseId,"archive");
  assert.equal(brief.urlIndex,0);
  assert.equal(brief.truncated,true);
  assert.match(brief.text,/Single unit/);
  assert.match(brief.structured[0],/280\.00/);
  assert.ok(small.content[0].text.length<large.content[0].text.length);
  assert.deepEqual(small.structuredContent,large.structuredContent);
  assert.equal(large.structuredContent.views[0].images.length,30);
});

test("Pi controls final delivery without losing pending regions", async t => {
  const old={SUPPLY_RESULT_SCHEMA:process.env.SUPPLY_RESULT_SCHEMA,SUPPLY_RESULT_KEYS:process.env.SUPPLY_RESULT_KEYS};
  t.after(()=>{for(const [k,v] of Object.entries(old)) if(v===undefined) delete process.env[k];else process.env[k]=v});
  process.env.SUPPLY_RESULT_SCHEMA=JSON.stringify({type:"object",properties:{}});
  process.env.SUPPLY_RESULT_KEYS=JSON.stringify({collection:"rows",key:"id",expected:["a","b"]});
  const tools={};
  research({registerTool(t){tools[t.name]=t},on(){}});
  const send=(id,final)=>tools.submit_result.execute("x",{rows:[{id}],final});
  assert.equal((await send("a",true)).terminate,false);
  assert.equal((await send("b",false)).terminate,false);
  assert.equal((await send("b",true)).terminate,true);
});

test("repeated search hits keep their handles without repeating the full payload", () => {
  const hooks={};
  research({registerTool(){},on(k,f){hooks[k]=f}});
  const hit={title:"same-title",url:"https://seller.example/product",snippet:"original excerpt"};
  const data={responseId:"search-id",queries:[{query:"one",results:[hit]},{query:"two",results:[hit]}]};
  const out=hooks.tool_result({toolName:"web_search",structuredContent:data,content:[{type:"text",text:"raw".repeat(10000)}]});
  assert.equal(out.content.length,1);
  assert.equal(out.content[0].text.match(/same-title/g).length,1);
  assert.equal(out.content[0].text.match(/\[r1\]/g).length,2);
  assert.equal(out.structuredContent,data);
});
