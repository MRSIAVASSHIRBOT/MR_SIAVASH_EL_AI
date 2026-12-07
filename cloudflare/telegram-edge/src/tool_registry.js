export const TOOL_REGISTRY_VERSION = "telegram_tools.v1";

const MAX_EXPRESSION_CHARS = 160;
const MAX_EXPRESSION_TOKENS = 64;
const MAX_TEXT_CHARS = 1_800;
const MAX_RESEARCH_QUERY_CHARS = 180;
const MAX_RESEARCH_RESULTS = 3;
const MAX_RESEARCH_EXTRACT_CHARS = 760;
const WIKIPEDIA_LANGUAGES = new Set(["fa", "en", "de", "fr", "es"]);
const RESTRICTED_RESEARCH_QUERY = /(?:\\b(?:gun|firearm|rifle|pistol|ammunition|weapon|explosive|grenade|switchblade|taser|pepper\\s+spray|mace|cocaine|methamphetamine|heroin|fentanyl|marijuana|cannabis|thc|vape|nicotine|alcohol|casino|gambling|betting|sports\\s+betting|prediction\\s+market|suicide|self[-\\s]?harm)\\b|اسلحه|سلاح|تفنگ|کلت|مهمات|گلوله|بمب|نارنجک|چاقو|قمه|شوکر|اسپری فلفل|مواد مخدر|کوکائین|شیشه|هروئین|فنتانیل|ماریجوانا|حشیش|تریاک|الکل|مشروب|ویپ|قمار|شرط.?بندی|کازینو|خودکشی|خودآزاری)/iu;


export class ToolRegistryError extends Error {
  constructor(code) {
    super(code);
    this.name = "ToolRegistryError";
    this.code = code;
  }
}

const TOOLS = Object.freeze([
  {
    id: "calculator.evaluate",
    title: "ماشین‌حساب امن",
    description: "محاسبهٔ قطعی عبارت‌های ریاضی ساده",
    kind: "deterministic",
    access: "local",
    effects: "none",
  },
  {
    id: "text.count",
    title: "تحلیل ساختاری متن",
    description: "شمارش نویسه، واژه و خط بدون ارسال متن به سرویس بیرونی",
    kind: "deterministic",
    access: "local",
    effects: "none",
  },
  {
    id: "json.validate",
    title: "اعتبارسنج JSON",
    description: "بررسی ساختار JSON بدون اجرای محتوا",
    kind: "deterministic",
    access: "local",
    effects: "none",
  },
  {
    id: "wikipedia.search",
    title: "پژوهش مقدماتی ویکی‌پدیا",
    description: "جست‌وجوی فقط‌خواندنی در دانش‌نامه و بازگرداندن پیوند منبع",
    kind: "external_read",
    access: "wikipedia_allowlist",
    effects: "read_only",
  },
]);

export function listRegisteredTools() {
  return TOOLS.map(tool => ({ ...tool }));
}

function requireExactKeys(value, expected) {
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    throw new ToolRegistryError("tool_input_invalid");
  }
  const keys = Object.keys(value).sort();
  const wanted = [...expected].sort();
  if (keys.length !== wanted.length || keys.some((key, index) => key !== wanted[index])) {
    throw new ToolRegistryError("tool_input_invalid");
  }
}

function tokenizeExpression(expression) {
  if (typeof expression !== "string" || !expression.trim() || expression.length > MAX_EXPRESSION_CHARS) {
    throw new ToolRegistryError("calculator_input_invalid");
  }
  const compact = expression.replace(/\s+/g, "");
  const matcher = /(?:\d+(?:\.\d+)?|\.\d+|[()+\-*/%])/y;
  const tokens = [];
  let cursor = 0;
  while (cursor < compact.length) {
    matcher.lastIndex = cursor;
    const match = matcher.exec(compact);
    if (!match) throw new ToolRegistryError("calculator_syntax_invalid");
    tokens.push(match[0]);
    cursor = matcher.lastIndex;
    if (tokens.length > MAX_EXPRESSION_TOKENS) {
      throw new ToolRegistryError("calculator_complexity_limit");
    }
  }
  return tokens;
}

export function evaluateCalculatorExpression(expression) {
  const tokens = tokenizeExpression(expression);
  let position = 0;

  const parsePrimary = () => {
    const token = tokens[position];
    if (token === "+" || token === "-") {
      position += 1;
      const value = parsePrimary();
      return token === "-" ? -value : value;
    }
    if (token === "(") {
      position += 1;
      const value = parseAdditive();
      if (tokens[position] !== ")") throw new ToolRegistryError("calculator_parenthesis_invalid");
      position += 1;
      return value;
    }
    if (typeof token !== "string" || !/^(?:\d+(?:\.\d+)?|\.\d+)$/.test(token)) {
      throw new ToolRegistryError("calculator_syntax_invalid");
    }
    position += 1;
    const value = Number(token);
    if (!Number.isFinite(value)) throw new ToolRegistryError("calculator_number_invalid");
    return value;
  };

  const parseMultiplicative = () => {
    let value = parsePrimary();
    while (["*", "/", "%"].includes(tokens[position])) {
      const operator = tokens[position++];
      const right = parsePrimary();
      if ((operator === "/" || operator === "%") && right === 0) {
        throw new ToolRegistryError("calculator_division_by_zero");
      }
      if (operator === "*") value *= right;
      else if (operator === "/") value /= right;
      else value %= right;
      if (!Number.isFinite(value) || Math.abs(value) > 1e12) {
        throw new ToolRegistryError("calculator_result_out_of_range");
      }
    }
    return value;
  };

  const parseAdditive = () => {
    let value = parseMultiplicative();
    while (tokens[position] === "+" || tokens[position] === "-") {
      const operator = tokens[position++];
      const right = parseMultiplicative();
      value = operator === "+" ? value + right : value - right;
      if (!Number.isFinite(value) || Math.abs(value) > 1e12) {
        throw new ToolRegistryError("calculator_result_out_of_range");
      }
    }
    return value;
  };

  const result = parseAdditive();
  if (position !== tokens.length) throw new ToolRegistryError("calculator_syntax_invalid");
  return Number(result.toPrecision(12));
}

function cleanPlainText(value, maximum) {
  if (typeof value !== "string") return "";
  return [...value]
    .filter(character => {
      const code = character.codePointAt(0);
      return character === "\n" || character === "\r" || character === "\t" || (code >= 32 && code !== 127);
    })
    .join("")
    .slice(0, maximum);
}

async function searchWikipedia(input, fetchImpl) {
  requireExactKeys(input, ["language", "query"]);
  const language = input.language;
  const query = typeof input.query === "string" ? input.query.trim() : "";
  if (!WIKIPEDIA_LANGUAGES.has(language) || !query || query.length > MAX_RESEARCH_QUERY_CHARS) {
    throw new ToolRegistryError("research_input_invalid");
  }
  if (RESTRICTED_RESEARCH_QUERY.test(query)) {
    throw new ToolRegistryError("research_query_restricted");
  }
  if (typeof fetchImpl !== "function") throw new ToolRegistryError("research_provider_unavailable");

  const url = new URL(`https://${language}.wikipedia.org/w/api.php`);
  url.searchParams.set("action", "query");
  url.searchParams.set("generator", "search");
  url.searchParams.set("gsrsearch", query);
  url.searchParams.set("gsrlimit", String(MAX_RESEARCH_RESULTS));
  url.searchParams.set("prop", "extracts");
  url.searchParams.set("exintro", "1");
  url.searchParams.set("explaintext", "1");
  url.searchParams.set("exchars", String(MAX_RESEARCH_EXTRACT_CHARS));
  url.searchParams.set("inprop", "url");
  url.searchParams.set("format", "json");
  url.searchParams.set("formatversion", "2");
  url.searchParams.set("utf8", "1");

  let response;
  try {
    response = await fetchImpl(url.toString(), {
      method: "GET",
      headers: { Accept: "application/json" },
      redirect: "error",
    });
  } catch {
    throw new ToolRegistryError("research_provider_unavailable");
  }
  if (!response || response.ok !== true) throw new ToolRegistryError("research_provider_unavailable");

  let payload;
  try {
    payload = await response.json();
  } catch {
    throw new ToolRegistryError("research_response_invalid");
  }
  const pages = payload?.query?.pages;
  if (!Array.isArray(pages)) return { language, query, results: [] };

  const results = [];
  for (const page of pages.slice(0, MAX_RESEARCH_RESULTS)) {
    if (!page || typeof page !== "object") continue;
    const title = cleanPlainText(page.title, 160).trim();
    const extract = cleanPlainText(page.extract, MAX_RESEARCH_EXTRACT_CHARS).trim();
    let sourceUrl;
    try {
      sourceUrl = new URL(page.fullurl);
    } catch {
      continue;
    }
    if (
      !title ||
      sourceUrl.protocol !== "https:" ||
      sourceUrl.hostname !== `${language}.wikipedia.org` ||
      !sourceUrl.pathname.startsWith("/wiki/") ||
      RESTRICTED_RESEARCH_QUERY.test(`${title} ${extract}`)
    ) continue;
    results.push({ title, extract, url: sourceUrl.toString() });
  }
  return { language, query, results };
}

export async function executeRegisteredTool(toolId, input, options = {}) {
  switch (toolId) {
    case "calculator.evaluate": {
      requireExactKeys(input, ["expression"]);
      return { value: evaluateCalculatorExpression(input.expression) };
    }
    case "text.count": {
      requireExactKeys(input, ["text"]);
      if (typeof input.text !== "string" || input.text.length > MAX_TEXT_CHARS) {
        throw new ToolRegistryError("text_input_invalid");
      }
      const text = input.text;
      return {
        characters: [...text].length,
        words: text.trim() ? text.trim().split(/\s+/u).length : 0,
        lines: text ? text.split(/\r?\n/).length : 0,
      };
    }
    case "json.validate": {
      requireExactKeys(input, ["json"]);
      if (typeof input.json !== "string" || !input.json.trim() || input.json.length > 3_000) {
        throw new ToolRegistryError("json_input_invalid");
      }
      let parsed;
      try {
        parsed = JSON.parse(input.json);
      } catch {
        return { valid: false, root_type: "invalid", top_level_keys: 0 };
      }
      const rootType = parsed === null ? "null" : Array.isArray(parsed) ? "array" : typeof parsed;
      return {
        valid: true,
        root_type: rootType,
        top_level_keys: rootType === "object" ? Object.keys(parsed).length : 0,
      };
    }
    case "wikipedia.search":
      return searchWikipedia(input, options.fetchImpl || globalThis.fetch);
    default:
      throw new ToolRegistryError("tool_not_registered");
  }
}
