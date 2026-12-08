/**
 * Cloudflare Native Worker connector for the canonical HUB Telegram API.
 *
 * Credentials are paired per Native Worker client and encrypted at rest in
 * NATIVE_DB. Native D1 tasks/notes remain local; only /hub* commands call HUB.
 */
const OWNER_CREDENTIAL_ID = "owner";
const CREDENTIAL_AAD = "MR_SIAVASH_EL_AI/native-hub-credential/v1";
const HKDF_SALT = "MR_SIAVASH_EL_AI/native-hub-key-derivation/v1";
const HKDF_INFO = "credential-encryption/aes-256-gcm";
const MAX_RESPONSE_BYTES = 32_768;
const MAX_REQUEST_BYTES = 4_096;
const UUID_V4 = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const ALLOWED_SCOPES = new Set([
  "status:read", "tasks:read", "tasks:create", "tasks:manage",
  "memory:search", "memory:write",
]);

export const HUB_NATIVE_CLIENT_ID_DEFAULT = "6f7853ee-5c0e-41c6-9aa4-a1b7b2c65e24";

export class HubNativeError extends Error {
  constructor(code) {
    super(code);
    this.name = "HubNativeError";
    this.code = code;
  }
}

function bytesFromBase64Url(value) {
  if (typeof value !== "string" || !/^[A-Za-z0-9_-]{43}$/.test(value)) {
    throw new HubNativeError("hub_encryption_key_invalid");
  }
  const normalized = value.replace(/-/g, "+").replace(/_/g, "/");
  let binary;
  try {
    binary = atob(normalized + "=");
  } catch {
    throw new HubNativeError("hub_encryption_key_invalid");
  }
  const bytes = Uint8Array.from(binary, (character) => character.charCodeAt(0));
  if (bytes.byteLength !== 32) throw new HubNativeError("hub_encryption_key_invalid");
  return bytes;
}

function toBase64Url(bytes) {
  let binary = "";
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
}

export function validateHubApiBaseUrl(value) {
  if (typeof value !== "string" || !value || value !== value.trim() || value.length > 512) {
    throw new HubNativeError("hub_api_url_invalid");
  }
  let parsed;
  try {
    parsed = new URL(value);
  } catch {
    throw new HubNativeError("hub_api_url_invalid");
  }
  const host = (parsed.hostname || "").toLowerCase();
  const loopback = ["localhost", "127.0.0.1", "::1"].includes(host);
  if (
    !parsed.hostname ||
    parsed.username ||
    parsed.password ||
    parsed.search ||
    parsed.hash ||
    !["", "/"].includes(parsed.pathname) ||
    (parsed.protocol !== "https:" && !(parsed.protocol === "http:" && loopback))
  ) {
    throw new HubNativeError("hub_api_url_invalid");
  }
  return parsed.origin;
}

function getClientId(env) {
  const value = env.HUB_NATIVE_CLIENT_ID || HUB_NATIVE_CLIENT_ID_DEFAULT;
  if (typeof value !== "string" || !UUID_V4.test(value)) {
    throw new HubNativeError("hub_client_id_invalid");
  }
  return value.toLowerCase();
}

function ownerTelegramId(env) {
  const value = String(env.ALLOWED_TELEGRAM_USER_ID || "");
  if (!/^[1-9]\d{0,19}$/.test(value)) throw new HubNativeError("hub_owner_id_invalid");
  const parsed = Number(value);
  if (!Number.isSafeInteger(parsed) || parsed <= 0) throw new HubNativeError("hub_owner_id_invalid");
  return parsed;
}

function nowSeconds(deps = {}) {
  const now = typeof deps.now === "function" ? deps.now() : Date.now();
  if (!Number.isFinite(now)) throw new HubNativeError("hub_clock_invalid");
  return Math.floor(now / 1000);
}

async function deriveEncryptionKey(env) {
  const raw = bytesFromBase64Url(env.QUEUE_ENCRYPTION_KEY);
  const material = await crypto.subtle.importKey("raw", raw, "HKDF", false, ["deriveKey"]);
  return crypto.subtle.deriveKey(
    {
      name: "HKDF",
      hash: "SHA-256",
      salt: new TextEncoder().encode(HKDF_SALT),
      info: new TextEncoder().encode(HKDF_INFO),
    },
    material,
    { name: "AES-GCM", length: 256 },
    false,
    ["encrypt", "decrypt"],
  );
}

async function encryptCredentialRecord(env, credentials) {
  const key = await deriveEncryptionKey(env);
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const plaintext = new TextEncoder().encode(JSON.stringify(credentials));
  const ciphertext = await crypto.subtle.encrypt(
    { name: "AES-GCM", iv, additionalData: new TextEncoder().encode(CREDENTIAL_AAD) },
    key,
    plaintext,
  );
  return JSON.stringify({
    version: 1,
    iv: Array.from(iv),
    ciphertext: Array.from(new Uint8Array(ciphertext)),
  });
}

async function decryptCredentialRecord(env, serialized) {
  let envelope;
  try {
    envelope = JSON.parse(serialized);
  } catch {
    throw new HubNativeError("hub_credential_record_invalid");
  }
  if (
    !envelope || envelope.version !== 1 ||
    !Array.isArray(envelope.iv) || envelope.iv.length !== 12 ||
    !envelope.iv.every((item) => Number.isInteger(item) && item >= 0 && item <= 255) ||
    !Array.isArray(envelope.ciphertext) || envelope.ciphertext.length < 16 ||
    envelope.ciphertext.length > 8_192 ||
    !envelope.ciphertext.every((item) => Number.isInteger(item) && item >= 0 && item <= 255)
  ) {
    throw new HubNativeError("hub_credential_record_invalid");
  }
  const key = await deriveEncryptionKey(env);
  let plaintext;
  try {
    plaintext = await crypto.subtle.decrypt(
      {
        name: "AES-GCM",
        iv: new Uint8Array(envelope.iv),
        additionalData: new TextEncoder().encode(CREDENTIAL_AAD),
      },
      key,
      new Uint8Array(envelope.ciphertext),
    );
  } catch {
    throw new HubNativeError("hub_credential_decryption_failed");
  }
  let credentials;
  try {
    credentials = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(plaintext));
  } catch {
    throw new HubNativeError("hub_credential_record_invalid");
  }
  return validateCredentials(credentials);
}

function validateCredentials(value) {
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    throw new HubNativeError("hub_credential_record_invalid");
  }
  const clientId = value.client_id;
  const accessToken = value.access_token;
  const refreshToken = value.refresh_token;
  const scopes = value.scopes;
  const accessExpiresAt = value.access_expires_at;
  const refreshExpiresAt = value.refresh_expires_at;
  if (
    typeof clientId !== "string" || !UUID_V4.test(clientId) ||
    typeof accessToken !== "string" || accessToken.length < 40 || accessToken.length > 256 ||
    typeof refreshToken !== "string" || refreshToken.length < 40 || refreshToken.length > 256 ||
    !Number.isSafeInteger(accessExpiresAt) || accessExpiresAt <= 0 ||
    !Number.isSafeInteger(refreshExpiresAt) || refreshExpiresAt <= 0 ||
    !Array.isArray(scopes) || scopes.length < 1 || scopes.length > ALLOWED_SCOPES.size ||
    scopes.some((scope) => typeof scope !== "string" || !ALLOWED_SCOPES.has(scope)) ||
    new Set(scopes).size !== scopes.length ||
    !scopes.includes("status:read")
  ) {
    throw new HubNativeError("hub_credential_record_invalid");
  }
  return {
    client_id: clientId.toLowerCase(),
    access_token: accessToken,
    refresh_token: refreshToken,
    access_expires_at: accessExpiresAt,
    refresh_expires_at: refreshExpiresAt,
    scopes: [...scopes].sort(),
  };
}

async function readStoredRecord(env) {
  if (!env.NATIVE_DB || typeof env.NATIVE_DB.prepare !== "function") {
    throw new HubNativeError("hub_storage_unavailable");
  }
  let row;
  try {
    row = await env.NATIVE_DB.prepare(
      "SELECT ciphertext, generation FROM native_hub_credentials WHERE credential_id = ?",
    ).bind(OWNER_CREDENTIAL_ID).first();
  } catch {
    throw new HubNativeError("hub_storage_unavailable");
  }
  if (!row) return null;
  if (
    typeof row.ciphertext !== "string" ||
    !Number.isSafeInteger(row.generation) ||
    row.generation < 1
  ) {
    throw new HubNativeError("hub_credential_record_invalid");
  }
  return {
    credentials: await decryptCredentialRecord(env, row.ciphertext),
    generation: row.generation,
  };
}

async function saveNewRecord(env, ciphertext) {
  let result;
  try {
    result = await env.NATIVE_DB.prepare(
      "INSERT INTO native_hub_credentials (credential_id, ciphertext, generation, updated_at) VALUES (?, ?, 1, ?) ON CONFLICT(credential_id) DO NOTHING",
    ).bind(OWNER_CREDENTIAL_ID, ciphertext, nowSeconds()).run();
  } catch {
    throw new HubNativeError("hub_storage_unavailable");
  }
  return Number(result?.meta?.changes || 0) === 1;
}

async function compareAndSwapRecord(env, previous, ciphertext) {
  let result;
  try {
    result = await env.NATIVE_DB.prepare(
      "UPDATE native_hub_credentials SET ciphertext = ?, generation = generation + 1, updated_at = ? WHERE credential_id = ? AND generation = ?",
    ).bind(ciphertext, nowSeconds(), OWNER_CREDENTIAL_ID, previous.generation).run();
  } catch {
    throw new HubNativeError("hub_storage_unavailable");
  }
  return Number(result?.meta?.changes || 0) === 1;
}

async function persistCredentials(env, credentials, previous = null) {
  const ciphertext = await encryptCredentialRecord(env, validateCredentials(credentials));
  if (previous) return compareAndSwapRecord(env, previous, ciphertext);
  return saveNewRecord(env, ciphertext);
}

function validateHubTokenResponse(payload, expectedClientId) {
  if (!payload || typeof payload !== "object" || Array.isArray(payload)) {
    throw new HubNativeError("hub_pairing_response_invalid");
  }
  const expiresIn = payload.expires_in;
  const refreshExpiresIn = payload.refresh_expires_in;
  const scopes = payload.scopes;
  if (
    payload.client_id !== expectedClientId ||
    payload.token_type !== "bearer" ||
    typeof payload.access_token !== "string" ||
    payload.access_token.length < 40 || payload.access_token.length > 256 ||
    typeof payload.refresh_token !== "string" ||
    payload.refresh_token.length < 40 || payload.refresh_token.length > 256 ||
    !Number.isSafeInteger(expiresIn) || expiresIn < 30 || expiresIn > 1800 ||
    !Number.isSafeInteger(refreshExpiresIn) || refreshExpiresIn < 3600 || refreshExpiresIn > 90 * 24 * 3600 ||
    !Array.isArray(scopes) || scopes.length < 1 || scopes.length > ALLOWED_SCOPES.size ||
    scopes.some((scope) => typeof scope !== "string" || !ALLOWED_SCOPES.has(scope)) ||
    new Set(scopes).size !== scopes.length ||
    !scopes.includes("status:read")
  ) {
    throw new HubNativeError("hub_pairing_response_invalid");
  }
  const now = Math.floor(Date.now() / 1000);
  return validateCredentials({
    client_id: expectedClientId,
    access_token: payload.access_token,
    refresh_token: payload.refresh_token,
    access_expires_at: now + expiresIn,
    refresh_expires_at: now + refreshExpiresIn,
    scopes,
  });
}

function assertResponseContentType(response) {
  const contentType = (response.headers.get("content-type") || "").split(";", 1)[0].trim().toLowerCase();
  if (contentType !== "application/json") throw new HubNativeError("hub_response_invalid");
}

async function readBoundedJson(response) {
  assertResponseContentType(response);
  const declared = response.headers.get("content-length");
  if (declared && /^\d+$/.test(declared) && Number(declared) > MAX_RESPONSE_BYTES) {
    throw new HubNativeError("hub_response_too_large");
  }
  const reader = response.body?.getReader();
  if (!reader) throw new HubNativeError("hub_response_invalid");
  const chunks = [];
  let totalBytes = 0;
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      totalBytes += value.byteLength;
      if (totalBytes > MAX_RESPONSE_BYTES) {
        try { await reader.cancel(); } catch { /* bounded response already rejected */ }
        throw new HubNativeError("hub_response_too_large");
      }
      chunks.push(value);
    }
  } catch (error) {
    if (error instanceof HubNativeError) throw error;
    throw new HubNativeError("hub_response_invalid");
  }
  const bytes = new Uint8Array(totalBytes);
  let offset = 0;
  for (const chunk of chunks) {
    bytes.set(chunk, offset);
    offset += chunk.byteLength;
  }
  try {
    const value = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(bytes));
    if (!value || typeof value !== "object" || Array.isArray(value)) {
      throw new Error("shape");
    }
    return value;
  } catch {
    throw new HubNativeError("hub_response_invalid");
  }
}

function validateInternalPath(path) {
  if (
    typeof path !== "string" ||
    !path.startsWith("/integrations/telegram/") ||
    path.includes("\\") ||
    path.includes("..") ||
    path.length > 512
  ) {
    throw new HubNativeError("hub_route_invalid");
  }
  return path;
}

async function fetchHubJson(env, path, { method = "GET", payload = null, headers = {}, fetchImpl = fetch } = {}) {
  const origin = validateHubApiBaseUrl(env.HUB_API_BASE_URL);
  const normalizedPath = validateInternalPath(path);
  const body = payload === null ? undefined : JSON.stringify(payload);
  if (body && new TextEncoder().encode(body).byteLength > MAX_REQUEST_BYTES) {
    throw new HubNativeError("hub_request_too_large");
  }
  let response;
  try {
    response = await fetchImpl(origin + normalizedPath, {
      method,
      headers: {
        "Accept": "application/json",
        ...(body ? { "Content-Type": "application/json" } : {}),
        ...headers,
      },
      ...(body ? { body } : {}),
      redirect: "manual",
      signal: AbortSignal.timeout(8_000),
    });
  } catch {
    throw new HubNativeError("hub_unavailable");
  }
  if (response.status >= 300 && response.status < 400) {
    throw new HubNativeError("hub_redirect_rejected");
  }
  if (!response.ok) {
    const status = response.status;
    throw new HubNativeError(status === 401 ? "hub_unauthorized" : status === 403 ? "hub_scope_denied" : status === 404 ? "hub_not_found" : status === 409 ? "hub_conflict" : "hub_request_failed");
  }
  return readBoundedJson(response);
}

function authHeaders(credentials, telegramUserId, idempotencyKey = null) {
  const result = {
    "Authorization": "Bearer " + credentials.access_token,
    "X-Telegram-User-Id": String(telegramUserId),
    "X-Request-ID": crypto.randomUUID(),
    "X-Correlation-ID": crypto.randomUUID(),
  };
  if (idempotencyKey !== null) result["Idempotency-Key"] = idempotencyKey;
  return result;
}

async function refreshCredentials(env, previous, deps = {}) {
  if (previous.credentials.refresh_expires_at <= nowSeconds(deps)) {
    throw new HubNativeError("hub_pairing_expired");
  }
  let response;
  try {
    response = await fetchHubJson(env, "/integrations/telegram/refresh", {
      method: "POST",
      payload: {
        refresh_token: previous.credentials.refresh_token,
        telegram_user_id: ownerTelegramId(env),
      },
      fetchImpl: deps.fetchImpl || fetch,
    });
  } catch (error) {
    if (error instanceof HubNativeError && error.code === "hub_unauthorized") {
      const rotated = await readStoredRecord(env);
      if (
        rotated &&
        rotated.generation > previous.generation &&
        rotated.credentials.client_id === previous.credentials.client_id &&
        rotated.credentials.access_expires_at > nowSeconds(deps) + 10
      ) {
        return rotated.credentials;
      }
      throw new HubNativeError("hub_pairing_revoked_or_expired");
    }
    throw error;
  }
  const next = validateHubTokenResponse(response, previous.credentials.client_id);
  if (JSON.stringify(next.scopes) !== JSON.stringify(previous.credentials.scopes)) {
    throw new HubNativeError("hub_scope_set_changed");
  }
  const stored = await persistCredentials(env, next, previous);
  if (stored) return next;

  // Another Worker isolate rotated the refresh token first. Use only its
  // encrypted read-back record; never retry the stale refresh token.
  const current = await readStoredRecord(env);
  if (current && current.credentials.client_id === previous.credentials.client_id &&
      current.credentials.access_expires_at > nowSeconds(deps) + 10) {
    return current.credentials;
  }
  throw new HubNativeError("hub_credential_rotation_conflict");
}

async function activeCredentials(env, telegramUserId, deps = {}) {
  if (telegramUserId !== ownerTelegramId(env)) throw new HubNativeError("hub_owner_required");
  let stored = await readStoredRecord(env);
  if (!stored) throw new HubNativeError("hub_not_paired");
  if (stored.credentials.refresh_expires_at <= nowSeconds(deps)) {
    throw new HubNativeError("hub_pairing_expired");
  }
  if (stored.credentials.access_expires_at <= nowSeconds(deps) + 30) {
    return refreshCredentials(env, stored, deps);
  }
  return stored.credentials;
}

export async function pairHubNativeClient(env, pairingCode, deps = {}) {
  if (typeof pairingCode !== "string" || !/^[A-Za-z0-9_-]{32,128}$/.test(pairingCode)) {
    throw new HubNativeError("hub_pairing_code_invalid");
  }
  const clientId = getClientId(env);
  const userId = ownerTelegramId(env);
  // A paired client may be replaced only after explicit owner unpair/revocation.
  if (await readStoredRecord(env)) throw new HubNativeError("hub_already_paired");
  const response = await fetchHubJson(env, "/integrations/telegram/exchange", {
    method: "POST",
    payload: {
      pairing_code: pairingCode,
      telegram_user_id: userId,
      client_id: clientId,
    },
    fetchImpl: deps.fetchImpl || fetch,
  });
  const credentials = validateHubTokenResponse(response, clientId);
  if (credentials.scopes.some((scope) => !ALLOWED_SCOPES.has(scope))) {
    throw new HubNativeError("hub_scope_set_invalid");
  }
  if (!await persistCredentials(env, credentials)) {
    throw new HubNativeError("hub_pairing_storage_conflict");
  }
  return {
    paired: true,
    client_id: clientId,
    scopes: credentials.scopes,
    access_expires_at: credentials.access_expires_at,
  };
}

export async function getHubNativeStatus(env, telegramUserId, deps = {}) {
  const credentials = await activeCredentials(env, telegramUserId, deps);
  const result = await fetchHubJson(env, "/integrations/telegram/status", {
    headers: authHeaders(credentials, telegramUserId),
    fetchImpl: deps.fetchImpl || fetch,
  });
  if (
    result.status !== "authenticated" ||
    result.client_id !== credentials.client_id ||
    !Array.isArray(result.scopes) ||
    result.scopes.some((scope) => !credentials.scopes.includes(scope)) ||
    JSON.stringify([...result.scopes].sort()) !== JSON.stringify(credentials.scopes)
  ) {
    throw new HubNativeError("hub_scope_set_changed");
  }
  return {
    status: "authenticated",
    client_id: credentials.client_id,
    label: typeof result.label === "string" ? result.label.slice(0, 64) : "EL_AI Native Worker",
    scopes: credentials.scopes,
  };
}

async function authorizedHubRequest(env, telegramUserId, path, options = {}, deps = {}) {
  const credentials = await activeCredentials(env, telegramUserId, deps);
  const requiredScope = options.requiredScope;
  if (typeof requiredScope !== "string" || !credentials.scopes.includes(requiredScope)) {
    throw new HubNativeError("hub_scope_denied");
  }
  const doRequest = (tokenRecord) => fetchHubJson(env, path, {
    method: options.method || "GET",
    payload: options.payload ?? null,
    headers: authHeaders(tokenRecord, telegramUserId, options.idempotencyKey ?? null),
    fetchImpl: deps.fetchImpl || fetch,
  });
  try {
    return await doRequest(credentials);
  } catch (error) {
    if (!(error instanceof HubNativeError) || error.code !== "hub_unauthorized") throw error;
    const latest = await readStoredRecord(env);
    if (!latest || latest.credentials.client_id !== credentials.client_id) {
      throw new HubNativeError("hub_pairing_revoked_or_expired");
    }
    const refreshed = await refreshCredentials(env, latest, deps);
    return doRequest(refreshed);
  }
}

export async function listHubNativeTodos(env, telegramUserId, deps = {}) {
  const result = await authorizedHubRequest(
    env, telegramUserId, "/integrations/telegram/todos?limit=20",
    { requiredScope: "tasks:read" }, deps,
  );
  if (!Array.isArray(result.todos) || result.todos.length > 50) throw new HubNativeError("hub_todos_contract_invalid");
  return result.todos.slice(0, 20).map((item) => {
    if (!item || typeof item !== "object" || typeof item.task_id !== "string" ||
        typeof item.description !== "string" || typeof item.status !== "string") {
      throw new HubNativeError("hub_todos_contract_invalid");
    }
    return { task_id: item.task_id, title: item.description.slice(0, 300), status: item.status };
  });
}

export async function createHubNativeTodo(env, telegramUserId, title, updateId, deps = {}) {
  const normalized = typeof title === "string" ? title.trim() : "";
  if (!normalized || normalized.length > 500) throw new HubNativeError("hub_todo_title_invalid");
  if (!Number.isSafeInteger(updateId) || updateId < 0) throw new HubNativeError("hub_update_id_invalid");
  const result = await authorizedHubRequest(
    env, telegramUserId, "/integrations/telegram/todos",
    {
      requiredScope: "tasks:create",
      method: "POST",
      idempotencyKey: "elai-native-todo:" + updateId,
      payload: { title: normalized },
    }, deps,
  );
  if (typeof result.task_id !== "string" || result.task_type !== "personal.todo") {
    throw new HubNativeError("hub_todo_contract_invalid");
  }
  return { task_id: result.task_id, title: normalized, status: result.status, created: result.created !== false };
}

export async function completeHubNativeTodo(env, telegramUserId, todoId, deps = {}) {
  if (typeof todoId !== "string" || !UUID_V4.test(todoId)) throw new HubNativeError("hub_todo_id_invalid");
  const result = await authorizedHubRequest(
    env, telegramUserId, "/integrations/telegram/todos/" + todoId.toLowerCase() + "/complete",
    { requiredScope: "tasks:manage", method: "POST", payload: {} }, deps,
  );
  if (!result.todo || result.todo.task_id !== todoId.toLowerCase()) {
    throw new HubNativeError("hub_todo_contract_invalid");
  }
  return { task_id: todoId.toLowerCase(), status: result.todo.status, changed: result.changed === true };
}

export async function listHubNativeMemories(env, telegramUserId, query = "", deps = {}) {
  const normalized = typeof query === "string" ? query.trim() : "";
  if (normalized.length > 200) throw new HubNativeError("hub_memory_query_invalid");
  const path = normalized
    ? "/integrations/telegram/memory/search"
    : "/integrations/telegram/memory?limit=20";
  const result = await authorizedHubRequest(
    env, telegramUserId, path,
    {
      requiredScope: "memory:search",
      ...(normalized ? { method: "POST", payload: { query: normalized, limit: 5 } } : {}),
    }, deps,
  );
  const items = normalized ? result.results : result.entries;
  if (!Array.isArray(items) || items.length > 50) throw new HubNativeError("hub_memories_contract_invalid");
  return items.slice(0, 20).map((item) => {
    if (!item || typeof item !== "object" || typeof item.content !== "string") {
      throw new HubNativeError("hub_memories_contract_invalid");
    }
    return {
      memory_id: typeof item.memory_id === "string" ? item.memory_id : typeof item.id === "string" ? item.id : "",
      category: typeof item.category === "string" ? item.category.slice(0, 80) : "یادداشت",
      content: item.content.slice(0, 500),
    };
  });
}

export async function createHubNativeMemory(env, telegramUserId, content, updateId, deps = {}) {
  const normalized = typeof content === "string" ? content.trim() : "";
  if (!normalized || normalized.length > 2_000) throw new HubNativeError("hub_memory_content_invalid");
  if (!Number.isSafeInteger(updateId) || updateId < 0) throw new HubNativeError("hub_update_id_invalid");
  const result = await authorizedHubRequest(
    env, telegramUserId, "/integrations/telegram/memory",
    {
      requiredScope: "memory:write",
      method: "POST",
      idempotencyKey: "elai-native-memory:" + updateId,
      payload: {
        memory_type: "unspecified",
        memory_stage: "retained",
        category: "telegram",
        content: normalized,
        provenance: "telegram-owner-authored",
        confidence: 0.7,
      },
    }, deps,
  );
  const memoryId = result.memory_id || result.id;
  if (typeof memoryId !== "string" || !UUID_V4.test(memoryId)) {
    throw new HubNativeError("hub_memory_contract_invalid");
  }
  return { memory_id: memoryId, created: result.created === true, replayed: result.replayed === true };
}

export async function disconnectHubNativeClient(env) {
  if (!env.NATIVE_DB || typeof env.NATIVE_DB.prepare !== "function") {
    throw new HubNativeError("hub_storage_unavailable");
  }
  try {
    await env.NATIVE_DB.prepare(
      "DELETE FROM native_hub_credentials WHERE credential_id = ?",
    ).bind(OWNER_CREDENTIAL_ID).run();
  } catch {
    throw new HubNativeError("hub_storage_unavailable");
  }
  return { disconnected: true };
}

export function getHubNativePairingInfo(env) {
  return {
    client_id: getClientId(env),
    telegram_user_id: ownerTelegramId(env),
    required_scopes: ["status:read", "tasks:read", "tasks:create", "tasks:manage", "memory:search", "memory:write"],
  };
}
