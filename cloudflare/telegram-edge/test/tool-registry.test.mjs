import test from "node:test";
import assert from "node:assert/strict";

import {
  executeRegisteredTool,
  evaluateCalculatorExpression,
  listRegisteredTools,
  TOOL_REGISTRY_VERSION,
  ToolRegistryError,
} from "../src/tool_registry.js";

test("tool registry is versioned, explicit and contains no side-effecting tools", () => {
  assert.equal(TOOL_REGISTRY_VERSION, "telegram_tools.v1");
  const tools = listRegisteredTools();
  assert.deepEqual(tools.map(item => item.id), [
    "calculator.evaluate",
    "text.count",
    "json.validate",
    "wikipedia.curated_lookup",
  ]);
  assert.ok(tools.every(item => ["none", "read_only"].includes(item.effects)));
});

test("calculator evaluates bounded arithmetic with precedence and parentheses", () => {
  assert.equal(evaluateCalculatorExpression("12 * (3 + 4)"), 84);
  assert.equal(evaluateCalculatorExpression("-5 + 2.5 * 4"), 5);
  assert.equal(evaluateCalculatorExpression("10 % 4"), 2);
});

test("calculator rejects code, malformed syntax, division by zero and excessive expressions", () => {
  for (const expression of [
    "globalThis.process.exit()",
    "1; fetch('https://example.com')",
    "2 ** 4",
    "(2 + 3",
    "5 / 0",
    "9".repeat(170),
    "2 3",
  ]) {
    assert.throws(() => evaluateCalculatorExpression(expression), ToolRegistryError);
  }
});

test("text count uses Unicode code points and returns no source text", async () => {
  const result = await executeRegisteredTool("text.count", { text: "سلام دنیا\nAI" });
  assert.deepEqual(result, { characters: 12, words: 3, lines: 2 });
  assert.equal("text" in result, false);
});

test("JSON validation parses data without executing or returning it", async () => {
  assert.deepEqual(
    await executeRegisteredTool("json.validate", { json: '{"ok":true,"count":2}' }),
    { valid: true, root_type: "object", top_level_keys: 2 },
  );
  assert.deepEqual(
    await executeRegisteredTool("json.validate", { json: '{"broken":' }),
    { valid: false, root_type: "invalid", top_level_keys: 0 },
  );
});

test("Wikipedia research uses the language allowlist and returns bounded cited results", async () => {
  let requested;
  const result = await executeRegisteredTool(
    "wikipedia.curated_lookup",
    { language: "fa", topic: "artificial_intelligence" },
    {
      fetchImpl: async (url, options) => {
        requested = { url: new URL(url), options };
        return {
          ok: true,
          json: async () => ({
            query: {
              pages: [
                {
                  title: "هوش مصنوعی",
                  extract: "متن معرفی",
                  fullurl: "https://fa.wikipedia.org/wiki/%D9%87%D9%88%D8%B4_%D9%85%D8%B5%D9%86%D9%88%D8%B9%DB%8C",
                },
                {
                  title: "نتیجهٔ نامعتبر",
                  extract: "نباید پذیرفته شود",
                  fullurl: "https://fa.wikipedia.org.evil.invalid/wiki/fake",
                },
              ],
            },
          }),
        };
      },
    },
  );
  assert.equal(requested.url.hostname, "fa.wikipedia.org");
  assert.equal(requested.url.searchParams.get("titles"), "Artificial intelligence");
  assert.equal(requested.options.redirect, "error");
  assert.equal(result.results.length, 1);
  assert.equal(result.results[0].title, "هوش مصنوعی");
  assert.equal(result.topic, "artificial_intelligence");
  assert.equal(result.results[0].url, "https://fa.wikipedia.org/wiki/%D9%87%D9%88%D8%B4_%D9%85%D8%B5%D9%86%D9%88%D8%B9%DB%8C");
});

test("Wikipedia research rejects unsupported languages and provider failures", async () => {
  await assert.rejects(
    executeRegisteredTool("wikipedia.curated_lookup", { language: "xx", topic: "python" }, {
      fetchImpl: async () => ({ ok: true, json: async () => ({ query: { pages: [] } }) }),
    }),
    error => error instanceof ToolRegistryError && error.code === "research_input_invalid",
  );
  await assert.rejects(
    executeRegisteredTool("wikipedia.curated_lookup", { language: "en", topic: "python" }, {
      fetchImpl: async () => ({ ok: false }),
    }),
    error => error instanceof ToolRegistryError && error.code === "research_provider_unavailable",
  );
});

test("unknown tool IDs and extra input fields fail closed", async () => {
  await assert.rejects(
    executeRegisteredTool("shell.run", { command: "echo unsafe" }),
    error => error instanceof ToolRegistryError && error.code === "tool_not_registered",
  );
  await assert.rejects(
    executeRegisteredTool("calculator.evaluate", { expression: "1 + 1", extra: true }),
    error => error instanceof ToolRegistryError && error.code === "tool_input_invalid",
  );
});


test("Wikipedia research rejects topics outside the curated educational allowlist before network access", async () => {
  let fetchCalls = 0;
  await assert.rejects(
    executeRegisteredTool("wikipedia.curated_lookup", { language: "en", topic: "unlisted-topic" }, {
      fetchImpl: async () => { fetchCalls += 1; return { ok: true, json: async () => ({}) }; },
    }),
    error => error instanceof ToolRegistryError && error.code === "research_topic_not_allowed",
  );
  assert.equal(fetchCalls, 0);
});

test("calculator does not merge separate numbers across whitespace", () => {
  assert.throws(() => evaluateCalculatorExpression("2 3"), ToolRegistryError);
});

test("research topic identifiers cannot access object prototype properties", async () => {
  let fetchCalls = 0;
  await assert.rejects(
    executeRegisteredTool("wikipedia.curated_lookup", { language: "en", topic: "__proto__" }, {
      fetchImpl: async () => { fetchCalls += 1; return { ok: true, json: async () => ({}) }; },
    }),
    error => error instanceof ToolRegistryError && error.code === "research_topic_not_allowed",
  );
  assert.equal(fetchCalls, 0);
});
