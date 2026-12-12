const OWNER_SCOPE = "owner";
const AUTONOMY_LEVELS = new Set(["off", "draft", "allowlist", "all"]);
const CUSTOMER_CONTEXT_TTL_SECONDS = 30 * 24 * 60 * 60;
const STYLE_SAMPLE_TTL_SECONDS = 90 * 24 * 60 * 60;
const LOG_TTL_SECONDS = 30 * 24 * 60 * 60;
const MAX_CONTEXT_MESSAGES = 8;
const MAX_CONTEXT_CHARS = 2800;
const MAX_STYLE_SAMPLES = 6;
const MAX_STYLE_SAMPLE_CHARS = 420;
const MAX_REPLY_CHARS = 1000;

function database(env) {
  if (!env?.NATIVE_DB || typeof env.NATIVE_DB.prepare !== "function") {
    throw new Error("business_autonomy_storage_unavailable");
  }
  return env.NATIVE_DB;
}

function safeText(value, limit) {
  if (typeof value !== "string") return "";
  return value
    .replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/g, " ")
    .trim()
    .slice(0, limit);
}

function decodeEncryptionKey(value) {
  if (typeof value !== "string" || !/^[A-Za-z0-9_-]{43}$/.test(value)) {
    throw new Error("business_autonomy_encryption_unavailable");
  }
  const normalized = value.replace(/-/g, "+").replace(/_/g, "/");
  const binary = atob(normalized + "=".repeat((4 - normalized.length % 4) % 4));
  const bytes = Uint8Array.from(binary, (character) => character.charCodeAt(0));
  if (bytes.byteLength !== 32) throw new Error("business_autonomy_encryption_key_invalid");
  return bytes;
}

export async function hashBusinessCustomer(env, connectionId, chatId) {
  if (
    typeof connectionId !== "string" ||
    !connectionId ||
    connectionId.length > 256 ||
    !Number.isSafeInteger(chatId) ||
    chatId <= 0
  ) throw new Error("business_customer_identity_invalid");

  const keyMaterial = await crypto.subtle.importKey(
    "raw",
    decodeEncryptionKey(env.QUEUE_ENCRYPTION_KEY),
    "HKDF",
    false,
    ["deriveKey"],
  );
  // Derive a domain-separated pseudonymization key instead of reusing the
  // AES-GCM conversation key directly for HMAC.
  const key = await crypto.subtle.deriveKey(
    {
      name: "HKDF",
      hash: "SHA-256",
      salt: new TextEncoder().encode("MR_SIAVASH_EL_AI:business-autonomy:v1"),
      info: new TextEncoder().encode("customer-chat-identity-hmac"),
    },
    keyMaterial,
    { name: "HMAC", hash: "SHA-256", length: 256 },
    false,
    ["sign"],
  );
  const digest = await crypto.subtle.sign(
    "HMAC",
    key,
    new TextEncoder().encode(connectionId + ":" + String(chatId)),
  );
  return Array.from(new Uint8Array(digest))
    .map((value) => value.toString(16).padStart(2, "0"))
    .join("");
}

export async function readBusinessAutonomyPreferences(env) {
  const row = await database(env).prepare(
    "SELECT autonomy_level,style_learning_enabled,updated_at " +
    "FROM native_business_autonomy_preferences WHERE owner_scope=? LIMIT 1",
  ).bind(OWNER_SCOPE).first();
  const level = AUTONOMY_LEVELS.has(row?.autonomy_level) ? row.autonomy_level : "off";
  return {
    autonomy_level: level,
    style_learning_enabled: row?.style_learning_enabled === 1 ? 1 : 0,
    updated_at: Number.isSafeInteger(row?.updated_at) ? row.updated_at : 0,
  };
}

export async function saveBusinessAutonomyPreferences(env, values, nowSeconds) {
  if (!Number.isSafeInteger(nowSeconds) || nowSeconds < 0) {
    throw new Error("business_autonomy_timestamp_invalid");
  }
  const current = await readBusinessAutonomyPreferences(env);
  const level = values.autonomyLevel === undefined
    ? current.autonomy_level
    : values.autonomyLevel;
  const styleEnabled = values.styleLearningEnabled === undefined
    ? current.style_learning_enabled
    : values.styleLearningEnabled;
  if (!AUTONOMY_LEVELS.has(level) || ![0, 1].includes(styleEnabled)) {
    throw new Error("business_autonomy_preference_invalid");
  }
  await database(env).prepare(
    "INSERT INTO native_business_autonomy_preferences " +
    "(owner_scope,autonomy_level,style_learning_enabled,updated_at) VALUES (?,?,?,?) " +
    "ON CONFLICT(owner_scope) DO UPDATE SET autonomy_level=excluded.autonomy_level," +
    "style_learning_enabled=excluded.style_learning_enabled,updated_at=excluded.updated_at",
  ).bind(OWNER_SCOPE, level, styleEnabled, nowSeconds).run();
  return { autonomy_level: level, style_learning_enabled: styleEnabled, updated_at: nowSeconds };
}

export async function getBusinessContactPolicy(env, connectionId, chatId) {
  const customerHash = await hashBusinessCustomer(env, connectionId, chatId);
  const row = await database(env).prepare(
    "SELECT policy FROM native_business_contact_policies " +
    "WHERE connection_id=? AND customer_chat_hash=? LIMIT 1",
  ).bind(connectionId, customerHash).first();
  return row?.policy === "allowed" || row?.policy === "blocked" ? row.policy : "default";
}

export async function setBusinessContactPolicy(env, connectionId, chatId, policy, nowSeconds) {
  if (!["allowed", "blocked", "default"].includes(policy)) {
    throw new Error("business_contact_policy_invalid");
  }
  const customerHash = await hashBusinessCustomer(env, connectionId, chatId);
  if (policy === "default") {
    await database(env).prepare(
      "DELETE FROM native_business_contact_policies WHERE connection_id=? AND customer_chat_hash=?",
    ).bind(connectionId, customerHash).run();
    return { policy, customerHash };
  }
  await database(env).prepare(
    "INSERT INTO native_business_contact_policies " +
    "(connection_id,customer_chat_hash,policy,updated_at) VALUES (?,?,?,?) " +
    "ON CONFLICT(connection_id,customer_chat_hash) DO UPDATE SET " +
    "policy=excluded.policy,updated_at=excluded.updated_at",
  ).bind(connectionId, customerHash, policy, nowSeconds).run();
  return { policy, customerHash };
}

function businessAutonomyFailureCode(error) {
  const explicitCode = typeof error?.code === "string" ? error.code : "";
  const explicitHttpStatus = Number(error?.status ?? error?.statusCode ?? error?.httpStatus);
  if (
    explicitCode === "workers_ai_provider_error" &&
    Number.isInteger(explicitHttpStatus) &&
    explicitHttpStatus >= 400 &&
    explicitHttpStatus <= 599
  ) return "workers_ai_http_" + explicitHttpStatus;
  const safeCodes = new Set([
    "workers_ai_not_configured",
    "workers_ai_request_failed",
    "workers_ai_capacity_or_rate_limit",
    "workers_ai_access_denied",
    "workers_ai_model_unavailable",
    "workers_ai_timeout",
    "workers_ai_invalid_request",
    "workers_ai_provider_error",
  ]);
  if (safeCodes.has(explicitCode)) return explicitCode;
  const message = typeof error?.message === "string" ? error.message : "";
  if (/workers_ai_not_configured/i.test(message)) return "workers_ai_not_configured";
  if (/rate.?limit|capacity|quota|overload/i.test(message)) return "workers_ai_capacity_or_rate_limit";
  const httpStatus = Number(error?.status ?? error?.statusCode ?? error?.httpStatus);
  if (/workers.?ai|inference|model|generation/i.test(message) && Number.isInteger(httpStatus) && httpStatus >= 400 && httpStatus <= 599) {
    return "workers_ai_http_" + httpStatus;
  }
  const embeddedStatus = message.match(/(?:http(?: status)?\\s*|status\\s*[:=]?\\s*)(4\\d\\d|5\\d\\d)\\b/i);
  if (/workers.?ai|inference|model|generation/i.test(message) && embeddedStatus) {
    return "workers_ai_http_" + embeddedStatus[1];
  }
  if (/workers.?ai|inference|model|generation/i.test(message)) return "workers_ai_request_failed";
  if (/sqlite|d1|database|storage/i.test(message)) return "business_storage_failed";
  if (/encrypt|decrypt|crypto/i.test(message)) return "business_encryption_failed";
  if (/telegram|sendmessage/i.test(message)) return "telegram_api_failed";
  return "unexpected_processing_error";
}

async function claimAutomationEvent(env, connectionId, customerHash, updateId, nowSeconds) {
  const result = await database(env).prepare(
    "INSERT OR IGNORE INTO native_business_automation_logs " +
    "(connection_id,customer_chat_hash,update_id,outcome,reason_code,model_id,created_at,expires_at) " +
    "VALUES (?,?,?,'processing','pending',NULL,?,?)",
  ).bind(
    connectionId,
    customerHash,
    updateId,
    nowSeconds,
    nowSeconds + LOG_TTL_SECONDS,
  ).run();
  return result?.meta?.changes === 1;
}

async function finishAutomationEvent(env, updateId, outcome, reasonCode, modelId, nowSeconds) {
  const allowed = new Set([
    "sent",
    "escalated",
    "skipped_blocked",
    "skipped_allowlist",
    "paused",
    "rate_limited",
    "failed",
    "delivery_unknown",
  ]);
  if (!allowed.has(outcome)) throw new Error("business_automation_outcome_invalid");
  await database(env).prepare(
    "UPDATE native_business_automation_logs SET outcome=?,reason_code=?,model_id=?,created_at=?,expires_at=? " +
    "WHERE update_id=? AND outcome='processing'",
  ).bind(
    outcome,
    safeText(reasonCode, 80) || null,
    safeText(modelId, 120) || null,
    nowSeconds,
    nowSeconds + LOG_TTL_SECONDS,
    updateId,
  ).run();
}

async function loadCustomerContext(env, connectionId, customerHash, nowSeconds, helpers) {
  const row = await database(env).prepare(
    "SELECT context_ciphertext,last_update_id,expires_at FROM native_business_customer_sessions " +
    "WHERE connection_id=? AND customer_chat_hash=? LIMIT 1",
  ).bind(connectionId, customerHash).first();
  if (!row?.context_ciphertext || Number(row.expires_at) <= nowSeconds) {
    return { messages: [], lastUpdateId: -1, disclosureSent: false };
  }
  try {
    const raw = await helpers.decrypt(row.context_ciphertext);
    const parsed = JSON.parse(raw);
    const messages = Array.isArray(parsed?.messages)
      ? parsed.messages.filter((item) =>
        item &&
        ["customer", "assistant", "owner"].includes(item.role) &&
        typeof item.text === "string"
      ).slice(-MAX_CONTEXT_MESSAGES)
      : [];
    return {
      messages,
      lastUpdateId: Number.isSafeInteger(row.last_update_id) ? row.last_update_id : -1,
      disclosureSent: row.disclosure_sent === 1,
    };
  } catch {
    return { messages: [], lastUpdateId: -1, disclosureSent: false };
  }
}

async function saveCustomerContext(
  env,
  connectionId,
  customerHash,
  messages,
  updateId,
  disclosureSent,
  nowSeconds,
  helpers,
) {
  const bounded = messages.slice(-MAX_CONTEXT_MESSAGES).map((item) => ({
    role: item.role,
    text: safeText(item.text, 420),
    at: Number.isSafeInteger(item.at) ? item.at : nowSeconds,
  })).filter((item) => item.text);
  while (bounded.length && JSON.stringify({ messages: bounded }).length > MAX_CONTEXT_CHARS) {
    bounded.shift();
  }
  const ciphertext = await helpers.encrypt(JSON.stringify({ messages: bounded }));
  await database(env).prepare(
    "INSERT INTO native_business_customer_sessions " +
    "(connection_id,customer_chat_hash,context_ciphertext,last_update_id,disclosure_sent,updated_at,expires_at) " +
    "VALUES (?,?,?,?,?,?,?) ON CONFLICT(connection_id,customer_chat_hash) DO UPDATE SET " +
    "context_ciphertext=excluded.context_ciphertext,last_update_id=MAX(" +
    "native_business_customer_sessions.last_update_id,excluded.last_update_id)," +
    "disclosure_sent=MAX(native_business_customer_sessions.disclosure_sent,excluded.disclosure_sent)," +
    "updated_at=excluded.updated_at,expires_at=excluded.expires_at",
  ).bind(
    connectionId,
    customerHash,
    ciphertext,
    updateId,
    disclosureSent ? 1 : 0,
    nowSeconds,
    nowSeconds + CUSTOMER_CONTEXT_TTL_SECONDS,
  ).run();
}

export async function rememberBusinessOwnerReply(env, connectionId, chatId, updateId, text, nowMs, helpers) {
  const normalized = safeText(text, 420);
  if (!normalized || !helpers?.encrypt || !helpers?.decrypt) return false;
  const nowSeconds = Math.floor(nowMs / 1000);
  const customerHash = await hashBusinessCustomer(env, connectionId, chatId);
  const current = await loadCustomerContext(env, connectionId, customerHash, nowSeconds, helpers);
  current.messages.push({ role: "owner", text: normalized, at: nowSeconds });
  await saveCustomerContext(
    env,
    connectionId,
    customerHash,
    current.messages,
    Math.max(updateId, current.lastUpdateId),
    false,
    nowSeconds,
    helpers,
  );
  return true;
}

async function listBusinessStyleSamples(env, nowSeconds, helpers) {
  const result = await database(env).prepare(
    "SELECT sample_ciphertext FROM native_business_style_examples " +
    "WHERE owner_scope=? AND expires_at>? ORDER BY created_at DESC LIMIT ?",
  ).bind(OWNER_SCOPE, nowSeconds, MAX_STYLE_SAMPLES).all();
  const samples = [];
  for (const row of result?.results || []) {
    try {
      const value = await helpers.decrypt(row.sample_ciphertext);
      const safe = safeText(value, MAX_STYLE_SAMPLE_CHARS);
      if (safe) samples.push(safe);
    } catch {
      // Ignore unreadable encrypted samples.
    }
  }
  return samples;
}

async function saveBusinessStyleSample(env, sample, nowSeconds, helpers) {
  const normalized = safeText(sample, MAX_STYLE_SAMPLE_CHARS);
  if (normalized.length < 8) return false;
  const ciphertext = await helpers.encrypt(normalized);
  await database(env).prepare(
    "INSERT INTO native_business_style_examples " +
    "(owner_scope,sample_id,sample_ciphertext,created_at,expires_at) VALUES (?,?,?,?,?)",
  ).bind(
    OWNER_SCOPE,
    crypto.randomUUID(),
    ciphertext,
    nowSeconds,
    nowSeconds + STYLE_SAMPLE_TTL_SECONDS,
  ).run();
  await database(env).prepare(
    "DELETE FROM native_business_style_examples WHERE owner_scope=? AND sample_id NOT IN " +
    "(SELECT sample_id FROM native_business_style_examples WHERE owner_scope=? " +
    "ORDER BY created_at DESC LIMIT ?)",
  ).bind(OWNER_SCOPE, OWNER_SCOPE, MAX_STYLE_SAMPLES).run();
  return true;
}

export async function handleBusinessAutonomyCommand(env, action, nowMs, helpers) {
  const nowSeconds = Math.floor(nowMs / 1000);
  const current = await readBusinessAutonomyPreferences(env);
  const value = (typeof action === "string" ? action.trim().toLowerCase() : "");
  if (!value) {
    const names = {
      off: "خاموش",
      draft: "پیشنهاد با تأیید مالک",
      allowlist: "خودکار فقط برای مخاطبان مجاز",
      all: "خودکار برای همه مخاطبان به‌جز مسدودها",
    };
    return {
      status: "business_autonomy_status",
      text: [
        "سطح استقلال پاسخ‌گویی هوشمند: " + names[current.autonomy_level],
        "یادگیری سبک نوشتاری: " + (current.style_learning_enabled ? "روشن" : "خاموش"),
        "",
        "/bizautonomy off — خاموش",
        "/bizautonomy draft — پیشنهاد پاسخ با تأیید تو",
        "/bizautonomy allowlist — پاسخ خودکار فقط به مخاطبان مجاز",
        "/bizautonomy all — پاسخ خودکار به همه به‌جز مخاطبان مسدود",
        "",
        "حالت‌های خودکار فقط پس از بررسی مجوز Telegram Business فعال می‌شوند. پیام‌های مهم یا حساس همیشه به تو ارجاع می‌شوند.",
      ].join("\n"),
    };
  }
  if (!AUTONOMY_LEVELS.has(value)) {
    return {
      status: "business_autonomy_invalid",
      text: "سطح معتبر نیست. از off، draft، allowlist یا all استفاده کن.",
    };
  }
  if (value === "allowlist" || value === "all") {
    if (!env.QUEUE_ENCRYPTION_KEY || (!env.AI || typeof env.AI.run !== "function")) {
      return {
        status: "business_autonomy_unavailable",
        text: "هوش مصنوعی یا کلید رمزگذاری در دسترس نیست؛ حالت خودکار فعال نشد.",
      };
    }
    const permitted = await helpers.ensureBusinessRights(["can_read_messages", "can_reply"]);
    if (!permitted) {
      return {
        status: "business_autonomy_rights_missing",
        text: "اتصال فعال Business با مجوزهای خواندن و پاسخ‌گویی پیدا نشد؛ حالت خودکار فعال نشد.",
      };
    }
  }
  await saveBusinessAutonomyPreferences(env, { autonomyLevel: value }, nowSeconds);
  if (value === "draft") {
    await helpers.setAiSuggestions(true, nowMs);
  } else {
    await helpers.setAiSuggestions(false, nowMs);
  }
  const labels = {
    off: "خاموش",
    draft: "پیشنهاد با تأیید مالک",
    allowlist: "پاسخ خودکار فقط برای مخاطبان مجاز",
    all: "پاسخ خودکار برای همه به‌جز مخاطبان مسدود",
  };
  return {
    status: "business_autonomy_updated",
    text: "سطح استقلال به «" + labels[value] + "» تغییر کرد.\nحالت‌های خودکار همچنان فقط برای پیام‌های معمولی و کم‌خطر پاسخ می‌دهند؛ موارد حساس به تو ارجاع می‌شوند.",
  };
}

export async function handleBusinessStyleCommand(env, argument, nowMs, helpers) {
  const nowSeconds = Math.floor(nowMs / 1000);
  const current = await readBusinessAutonomyPreferences(env);
  const value = typeof argument === "string" ? argument.trim() : "";
  if (!value || value.toLowerCase() === "status") {
    const samples = await listBusinessStyleSamples(env, nowSeconds, helpers);
    return {
      status: "business_style_status",
      text: [
        "یادگیری سبک نوشتاری: " + (current.style_learning_enabled ? "روشن" : "خاموش"),
        "نمونه‌های ذخیره‌شده: " + samples.length + " از " + MAX_STYLE_SAMPLES,
        "",
        "/bizstyle on — استفاده از نمونه‌ها در پاسخ‌ها",
        "/bizstyle off — توقف استفاده از نمونه‌ها",
        "/bizstyle add متن نمونه — افزودن نمونه‌ای که خودت نوشته‌ای",
      ].join("\n"),
    };
  }
  const [action, ...rest] = value.split(/\s+/);
  const tail = rest.join(" ").trim();
  if (action.toLowerCase() === "on" || action.toLowerCase() === "off") {
    const enabled = action.toLowerCase() === "on" ? 1 : 0;
    await saveBusinessAutonomyPreferences(env, { styleLearningEnabled: enabled }, nowSeconds);
    return {
      status: enabled ? "business_style_enabled" : "business_style_disabled",
      text: enabled
        ? "سبک نوشتاری فعال شد. فقط نمونه‌هایی که خودت با /bizstyle add ثبت می‌کنی برای تنظیم لحن استفاده می‌شوند."
        : "استفاده از نمونه‌های سبک نوشتاری متوقف شد؛ نمونه‌های رمزگذاری‌شده حذف نشدند.",
    };
  }
  if (action.toLowerCase() === "add") {
    if (!tail || Array.from(tail).length < 8 || Array.from(tail).length > MAX_STYLE_SAMPLE_CHARS) {
      return {
        status: "business_style_sample_invalid",
        text: "نمونه باید بین ۸ تا " + MAX_STYLE_SAMPLE_CHARS + " نویسه باشد.",
      };
    }
    const stored = await saveBusinessStyleSample(env, tail, nowSeconds, helpers);
    if (!stored) {
      return { status: "business_style_sample_invalid", text: "نمونه نوشتاری معتبر نیست." };
    }
    await saveBusinessAutonomyPreferences(env, { styleLearningEnabled: 1 }, nowSeconds);
    return {
      status: "business_style_sample_saved",
      text: "نمونه نوشتاری به‌صورت رمزگذاری‌شده ذخیره شد و یادگیری سبک فعال است. این نمونه فقط برای لحن و ساختار استفاده می‌شود، نه برای کپی‌کردن ادعاها یا اطلاعات آن.",
    };
  }
  return {
    status: "business_style_invalid",
    text: "روش استفاده: /bizstyle on | off | status | add متن نمونه",
  };
}

export async function handleBusinessContactReplyCommand(env, connectionId, chatId, argument, nowMs) {
  const action = typeof argument === "string" ? argument.trim().toLowerCase() : "";
  const policyMap = { allow: "allowed", block: "blocked", default: "default" };
  const policy = policyMap[action];
  if (!policy) {
    return {
      status: "business_contact_invalid",
      text: "روش استفاده در پاسخ به پیام مخاطب: /bizcontact allow | block | default",
    };
  }
  await setBusinessContactPolicy(
    env,
    connectionId,
    chatId,
    policy,
    Math.floor(nowMs / 1000),
  );
  const labels = {
    allowed: "مجاز شد و در حالت allowlist پاسخ خودکار دریافت می‌کند.",
    blocked: "مسدود شد و پاسخ خودکار دریافت نخواهد کرد.",
    default: "به وضعیت پیش‌فرض برگشت.",
  };
  return { status: "business_contact_policy_updated", text: "مخاطب " + labels[policy] };
}

export async function clearBusinessCustomerMemory(env, connectionId, chatId) {
  const customerHash = await hashBusinessCustomer(env, connectionId, chatId);
  await database(env).prepare(
    "DELETE FROM native_business_customer_sessions WHERE connection_id=? AND customer_chat_hash=?",
  ).bind(connectionId, customerHash).run();
  return true;
}

export async function handleBusinessContactsCommand(env) {
  const result = await database(env).prepare(
    "SELECT policy,COUNT(*) AS total FROM native_business_contact_policies GROUP BY policy",
  ).all();
  const counts = { allowed: 0, blocked: 0 };
  for (const row of result?.results || []) {
    if (row.policy === "allowed" || row.policy === "blocked") {
      counts[row.policy] = Number(row.total) || 0;
    }
  }
  return {
    status: "business_contacts_reported",
    text: [
      "فهرست سیاست‌های مخاطبان Telegram Business",
      "مجاز: " + counts.allowed,
      "مسدود: " + counts.blocked,
      "",
      "برای تغییر سیاست، در گفت‌وگوی Business روی پیام مخاطب Reply کن و /bizcontact allow یا /bizcontact block بفرست.",
      "برای بازگشت به حالت پیش‌فرض: /bizcontact default",
      "این فهرست فقط سیاست‌ها را می‌شمارد؛ شناسه یا متن خصوصی مخاطبان نمایش داده نمی‌شود.",
    ].join("\n"),
  };
}

export async function handleBusinessReportCommand(env, nowMs) {
  const nowSeconds = Math.floor(nowMs / 1000);
  const db = database(env);
  await db.prepare(
    "DELETE FROM native_business_automation_logs WHERE expires_at<=?",
  ).bind(nowSeconds).run();
  const result = await db.prepare(
    "SELECT outcome,COUNT(*) AS total FROM native_business_automation_logs " +
    "WHERE created_at>=? GROUP BY outcome ORDER BY outcome",
  ).bind(nowSeconds - 7 * 24 * 60 * 60).all();
  const counts = new Map((result?.results || []).map((row) => [row.outcome, Number(row.total) || 0]));
  const labels = {
    sent: "پاسخ خودکار ارسال‌شده",
    escalated: "ارجاع‌شده به مالک",
    skipped_blocked: "مخاطب مسدود",
    skipped_allowlist: "خارج از فهرست مجاز",
    paused: "متوقف‌شده",
    rate_limited: "محدودیت نرخ",
    failed: "خطا",
    delivery_unknown: "نتیجه ارسال نامشخص",
    processing: "در حال پردازش",
  };
  const total = [...counts.values()].reduce((sum, value) => sum + value, 0);
  const lines = [
    "گزارش پاسخ‌گوی هوشمند Business — ۷ روز اخیر",
    "کل رویدادهای ثبت‌شده: " + total,
  ];
  for (const [key, label] of Object.entries(labels)) {
    if (counts.has(key)) lines.push(label + ": " + counts.get(key));
  }
  lines.push("", "متن پیام‌ها و شناسه واقعی مخاطبان در این گزارش ذخیره یا نمایش داده نمی‌شود.");
  return { status: "business_report_ready", text: lines.join("\n") };
}

export async function handleBusinessAutonomyMessage({
  env,
  message,
  connection,
  updateId,
  nowMs,
  settings,
  helpers,
}) {
  const db = database(env);
  const nowSeconds = Math.floor(nowMs / 1000);
  if (!settings || !["allowlist", "all"].includes(settings.autonomy_level)) {
    return { status: "business_autonomy_disabled" };
  }
  if (
    !Number.isSafeInteger(updateId) ||
    updateId < 0 ||
    !connection ||
    typeof connection.id !== "string" ||
    !helpers?.extractText ||
    !helpers?.generate ||
    !helpers?.encrypt ||
    !helpers?.decrypt ||
    !helpers?.sendBusiness ||
    !helpers?.revalidate ||
    !helpers?.hasRights
  ) return { status: "business_autonomy_unavailable" };

  const customerHash = await hashBusinessCustomer(env, connection.id, message.chat.id);
  if (!await claimAutomationEvent(env, connection.id, customerHash, updateId, nowSeconds)) {
    return { status: "business_autonomy_duplicate" };
  }
  const finish = (outcome, reason, model) =>
    finishAutomationEvent(env, updateId, outcome, reason, model, Math.floor(
      typeof helpers.now === "function" ? helpers.now() / 1000 : Date.now() / 1000
    ));
  let stage = "contact_policy";
  let sendAttempted = false;
  let sendConfirmed = false;

  try {
    const policy = await getBusinessContactPolicy(env, connection.id, message.chat.id);
    if (policy === "blocked") {
      await finish("skipped_blocked", "contact_blocked", null);
      return { status: "business_contact_blocked" };
    }
    if (settings.autonomy_level === "allowlist" && policy !== "allowed") {
      await finish("skipped_allowlist", "contact_not_allowlisted", null);
      return { status: "business_contact_not_allowlisted" };
    }

    stage = "message_extract";
    const sourceText = safeText(helpers.extractText(message), 1800);
    if (!sourceText) {
      await helpers.notifyOwner(
        "یک پیام Business بدون متن قابل پردازش دریافت شد. برای جلوگیری از برداشت اشتباه، پاسخ خودکار ارسال نشد؛ پیام را در Telegram Business بررسی کن.",
      );
      await finish("escalated", "unsupported_or_empty_message", null);
      return { status: "business_message_referred_non_text" };
    }

    stage = "rate_limit";
    const ownerCount = await helpers.incrementRateLimit(nowMs, "owner");
    const globalCount = await helpers.incrementRateLimit(nowMs, "global");
    if (ownerCount > 8 || globalCount > 60) {
      await finish("rate_limited", "ai_rate_limit", null);
      return { status: "business_autonomy_rate_limited" };
    }

    stage = "sensitive_topic_gate";
    // Deterministic escalation gate for sensitive or consequential topics.
    // These checks run before model inference; the model cannot override them.
    const sensitiveTopicPattern = /پرداخت|واریز|بازپرداخت|مرجوع|تخفیف|قیمت|صورتحساب|شکایت|نارضایتی|قرارداد|حقوقی|قانونی|پزشک|پزشکی|سلامت|بیماری|دارو|خطر|اضطراری|تهدید|رمز(?:عبور)?|کلمه.?عبور|کد.?تأیید|کد.?تایید|رمز.?یکبار.?مصرف|اطلاعات.?بانکی|شماره.?کارت|کد.?ملی|نشانی|آدرس|اطلاعات.?شخصی|payment|refund|chargeback|discount|invoice|complaint|legal|contract|medical|health|medicine|emergency|threat|password|credential|one.?time.?code|otp|bank.?account|credit.?card|personal.?data/i;
    const ownerKnowledgeRequiredPattern = /ساعات?(?: کاری| پاسخ.?گویی)?|ساعت(?:ها|های)?(?: کاری| پاسخ.?گویی)?|زمان(?: کاری| پاسخ.?گویی)|پاسخ.?گویی|موجودی|محصول|خدمات|شرایط(?: ارسال| بازگشت)?|ارسال|تحویل|مرسوله|آدرس فروشگاه|موقعیت فروشگاه|سیاست|قوانین|ضمانت|گارانتی|hours|business.?hours|opening.?hours|working.?hours|availability|stock|inventory|products?|services?|shipping|delivery|store.?address|store.?location|polic(?:y|ies)|warrant(?:y|ies)|guarantee/i;
    const sensitiveTopic = sensitiveTopicPattern.test(sourceText);
    const needsOwnerKnowledge = ownerKnowledgeRequiredPattern.test(sourceText);
    if (sensitiveTopic || needsOwnerKnowledge) {
      await helpers.notifyOwner([
        sensitiveTopic
          ? "پیام Business به‌دلیل موضوع حساس یا دارای پیامد مهم، به بررسی تو ارجاع شد."
          : "پیام Business به اطلاعات تأییدشده درباره کسب‌وکار نیاز دارد که هنوز در اختیار دستیار نیست؛ برای جلوگیری از ساختن اطلاعات، به بررسی تو ارجاع شد.",
        "متن پیام: " + sourceText.slice(0, 700),
        "",
        "هیچ درخواست مدلی اجرا نشد و هیچ پاسخ خودکاری ارسال نشد.",
      ].join("\\n"));
      await finish(
        "escalated",
        sensitiveTopic ? "deterministic_sensitive_topic" : "business_fact_requires_owner",
        null,
      );
      return { status: "business_message_escalated", importance: "important" };
    }

    stage = "context_load";
    const context = await loadCustomerContext(
      env,
      connection.id,
      customerHash,
      nowSeconds,
      helpers,
    );
    const contextMessages = context.messages.slice(-MAX_CONTEXT_MESSAGES);
    contextMessages.push({ role: "customer", text: sourceText.slice(0, 420), at: nowSeconds });
    stage = "style_samples";
    const styleSamples = settings.style_learning_enabled === 1
      ? await listBusinessStyleSamples(env, nowSeconds, helpers)
      : [];
    stage = "model_generation";
    const generated = await helpers.generate({
      sourceText,
      contextMessages,
      styleSamples,
    });
    const model = safeText(generated?.model, 120);
    let parsed;
    stage = "model_parse";
    try {
      const raw = String(generated?.text || "").trim()
        .replace(/^\x60{3}(?:json)?\s*/i, "")
        .replace(/\s*\x60{3}$/, "");
      parsed = JSON.parse(raw);
    } catch {
      await helpers.notifyOwner(
        "پاسخ‌گوی هوشمند نتوانست خروجی معتبر تولید کند؛ هیچ پاسخی برای مخاطب ارسال نشد.",
      );
      await finish("failed", "invalid_model_output", model);
      return { status: "business_autonomy_invalid_model_output" };
    }

    stage = "model_validation";
    const importance = parsed?.importance;
    const escalation = parsed?.escalate === true ||
      importance === "important" ||
      importance === "urgent";
    const reason = safeText(parsed?.reason, 140);
    if (!["normal", "important", "urgent"].includes(importance)) {
      await helpers.notifyOwner(
        "طبقه‌بندی پیام Business معتبر نبود؛ برای جلوگیری از ارسال اشتباه، پیام به بررسی دستی ارجاع شد.",
      );
      await finish("escalated", "invalid_importance_classification", model);
      return { status: "business_message_referred_invalid_classification" };
    }

    if (escalation) {
      await helpers.notifyOwner([
        "پیام مهم نیازمند بررسی توست.",
        "سطح اهمیت: " + (importance === "urgent" ? "فوری" : "مهم"),
        "دلیل تشخیص: " + (reason || "نیازمند بررسی انسانی"),
        "متن پیام: " + sourceText.slice(0, 700),
        "",
        "هیچ پاسخ خودکاری برای این پیام ارسال نشد.",
      ].join("\n"));
      await finish("escalated", "model_flagged_important", model);
      return { status: "business_message_escalated", importance };
    }

    const rawReply = parsed?.reply;
    if (typeof rawReply !== "string" || Array.from(rawReply).length > MAX_REPLY_CHARS) {
      await helpers.notifyOwner(
        "پاسخ مدل از سقف طول مجاز عبور کرد؛ ارسال متوقف شد و پیام به بررسی دستی ارجاع شد.",
      );
      await finish("escalated", "reply_length_invalid", model);
      return { status: "business_message_escalated", importance: "important" };
    }
    const replyText = safeText(rawReply, MAX_REPLY_CHARS);
    if (!replyText) {
      await helpers.notifyOwner(
        "پاسخ پیشنهادی معتبر یا قابل‌استفاده نبود؛ هیچ پاسخی ارسال نشد و پیام برای بررسی دستی علامت‌گذاری شد.",
      );
      await finish("escalated", "empty_or_invalid_reply", model);
      return { status: "business_message_escalated", importance: "important" };
    }

    stage = "rights_revalidation";
    const current = await helpers.revalidate(connection.id);
    if (!helpers.hasRights(current, "can_read_messages", "can_reply")) {
      await finish("paused", "business_rights_changed_before_send", model);
      return { status: "business_reply_permission_missing" };
    }

    // Re-read the owner-controlled stop switch and contact policy after the
    // external permission lookup, immediately before sending to Telegram.
    stage = "pre_send_policy_check";
    const currentSettings = await readBusinessAutonomyPreferences(env);
    if (!["allowlist", "all"].includes(currentSettings.autonomy_level)) {
      await finish("paused", "autonomy_disabled_before_send", model);
      return { status: "business_autonomy_paused_before_send" };
    }
    const latestPolicy = await getBusinessContactPolicy(env, connection.id, message.chat.id);
    if (latestPolicy === "blocked" ||
        (currentSettings.autonomy_level === "allowlist" && latestPolicy !== "allowed")) {
      await finish("paused", "contact_policy_changed_before_send", model);
      return { status: "business_contact_policy_changed" };
    }

    // Send only the generated reply text. AI/privacy disclosure belongs in
    // the Business profile or a separate policy notice, not every reply.
    const outgoing = replyText;
    stage = "telegram_send";
    try {
      sendAttempted = true;
      await helpers.sendBusiness(current.id, message.chat.id, message.message_id, outgoing);
      sendConfirmed = true;
    } catch {
      await helpers.notifyOwner(
        "ارسال پاسخ Business نتیجه قطعی نداشت. برای جلوگیری از پیام تکراری، ارسال خودکار دوباره انجام نمی‌شود؛ گفت‌وگو را دستی بررسی کن.",
      );
      await finish("delivery_unknown", "telegram_delivery_unknown", model);
      return { status: "business_autonomy_delivery_unknown" };
    }

    stage = "automation_record";
    await finish("sent", "automatic_ai_reply_sent", model);
    contextMessages.push({ role: "assistant", text: replyText, at: nowSeconds });
    try {
      stage = "context_save";
      await saveCustomerContext(
        env,
        connection.id,
        customerHash,
        contextMessages,
        updateId,
        false,
        nowSeconds,
        helpers,
      );
    } catch {
      await helpers.notifyOwner(
        "پاسخ Business ارسال شد، اما ذخیره حافظه رمزگذاری‌شده مخاطب انجام نشد. ارسال دوباره صورت نمی‌گیرد.",
      ).catch(() => {});
    }
    return { status: "business_autonomy_reply_sent", model };
  } catch (error) {
    const reasonCode = businessAutonomyFailureCode(error);
    const failedModel = typeof error?.aiModel === "string" ? error.aiModel.slice(0, 120) : null;
    const safeStage = typeof stage === "string" && /^[a-z_]{1,40}$/.test(stage) ? stage : "unknown";
    const errorName = error instanceof Error && /^[A-Za-z][A-Za-z0-9_]{0,60}$/.test(error.name)
      ? error.name
      : "UnknownError";
    console.error("business_autonomy_processing_failed", {
      stage: safeStage,
      error_name: errorName,
      reason_code: reasonCode,
    });
    if (sendAttempted) {
      const outcome = sendConfirmed ? "sent" : "delivery_unknown";
      const deliveryCode = sendConfirmed ? reasonCode : "telegram_delivery_unknown";
      await finish(outcome, deliveryCode, failedModel).catch(() => {});
      await helpers.notifyOwner(
        sendConfirmed
          ? "ارسال پاسخ Business تأیید شد، اما مرحله «" + safeStage + "» کامل نشد. برای جلوگیری از ارسال تکراری، پیام دوباره ارسال نمی‌شود؛ گفت‌وگو را دستی بررسی کن. کد: " + reasonCode
          : "نتیجه ارسال پاسخ Business نامشخص است. برای جلوگیری از پیام تکراری، ارسال دوباره انجام نمی‌شود؛ گفت‌وگو را دستی بررسی کن. مرحله: " + safeStage,
      ).catch(() => {});
      return {
        status: sendConfirmed ? "business_autonomy_post_send_failed" : "business_autonomy_delivery_unknown",
        reasonCode,
        stage: safeStage,
      };
    }
    await finish("failed", reasonCode, failedModel).catch(() => {});
    await helpers.notifyOwner(
      "پردازش پاسخ‌گوی هوشمند Business در مرحله «" + safeStage + "» متوقف شد و پاسخی برای مخاطب ارسال نشد.\nکد تشخیصی: " + reasonCode,
    ).catch(() => {});
    return { status: "business_autonomy_failed", reasonCode, stage: safeStage };
  }
}

export async function listBusinessContactPolicies(env) {
  const result = await database(env).prepare(
    "SELECT customer_chat_hash,policy,updated_at FROM native_business_contact_policies " +
    "ORDER BY updated_at DESC LIMIT 30",
  ).all();
  return Array.isArray(result?.results) ? result.results : [];
}

export async function getBusinessAutomationLogCount(env) {
  const result = await database(env).prepare(
    "SELECT COUNT(*) AS total FROM native_business_automation_logs",
  ).first();
  return Number(result?.total) || 0;
}
