import { assertBridgeHubStatusSchema, assertBridgeRuntimeStatusSchema, assertTelegramJobFileSchema, findQueueDatabaseBinding } from "./d1-schema.mjs";
import { getPromotedDeploymentWithRetry, getUploadedVersionWithRetry } from "./deploy-retry.mjs";
import { assertNativeBusinessTable, assertNativeCoreSchema, findNativeDatabaseBinding } from "./native-business-schema.mjs";
import { spawnSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";

const accountId = process.env.CLOUDFLARE_ACCOUNT_ID;
const apiToken = process.env.CLOUDFLARE_API_TOKEN;
const commitSha = process.env.GITHUB_SHA;
const workerName = "mr-siavash-el-ir-bot";
const compatibilityDate = "2026-11-30";
const expectedBindings = [
  ["AI", "ai"],
  ["AI_MODEL", "plain_text"],
  ["ALLOWED_TELEGRAM_USER_ID", "plain_text"],
  ["BRIDGE_SHARED_SECRET", "secret_text"],
  ["DB", "d1"],
  ["NATIVE_DB", "d1"],
  ["QUEUE_ENCRYPTION_KEY", "secret_text"],
  ["TELEGRAM_BOT_TOKEN", "secret_text"],
  ["TELEGRAM_BUSINESS_UPDATES_ENABLED", "plain_text"],
  ["TELEGRAM_RUNTIME_MODE", "plain_text"],
  ["TELEGRAM_WEBHOOK_SECRET", "secret_text"],
  ["TELEGRAM_WEBHOOK_URL", "plain_text"],
  ["WEBHOOK_SETUP_SECRET", "secret_text"],
];
const keepBindingTypes = ["ai", "d1", "plain_text", "secret_text"];

if (!accountId || !/^[a-f0-9]{32}$/i.test(accountId)) {
  throw new Error("CLOUDFLARE_ACCOUNT_ID is missing or malformed.");
}
if (!apiToken) throw new Error("CLOUDFLARE_API_TOKEN is not configured.");
if (!commitSha || !/^[a-f0-9]{40}$/i.test(commitSha)) {
  throw new Error("GITHUB_SHA is missing or malformed.");
}

const basePath = `/accounts/${accountId}/workers/scripts/${workerName}`;
async function api(method, path, body) {
  const response = await fetch(`https://api.cloudflare.com/client/v4${path}`, {
    method,
    headers: {
      Authorization: `Bearer ${apiToken}`,
      ...(body instanceof FormData ? {} : body ? { "content-type": "application/json" } : {}),
    },
    body: body instanceof FormData ? body : body ? JSON.stringify(body) : undefined,
  });
  let payload;
  try {
    payload = await response.json();
  } catch {
    throw new Error(`Cloudflare API returned a non-JSON response (HTTP ${response.status}).`);
  }
  if (!response.ok || payload.success !== true) {
    const code = payload.errors?.[0]?.code;
    throw new Error(`Cloudflare API ${method} failed (HTTP ${response.status}${code ? `, code ${code}` : ""}).`);
  }
  return payload.result;
}
function bindingInventory(bindings) {
  return (bindings || []).map(({ name, type }) => [name, type].join(":")).sort();
}
function assertBindings(bindings, label, expectedInventories = [expectedBindings]) {
  const actual = bindingInventory(bindings);
  const matches = expectedInventories.some((expectedPairs) => {
    const expected = expectedPairs.map(([name, type]) => `${name}:${type}`).sort();
    return JSON.stringify(actual) === JSON.stringify(expected);
  });
  if (!matches) {
    throw new Error(`${label}: Worker binding inventory changed; deployment stopped safely.`);
  }
}
function activeVersion(deployments) {
  const latest = deployments?.[0];
  const versions = latest?.versions || [];
  if (!latest || versions.length !== 1 || versions[0].percentage !== 100) {
    throw new Error("Current production deployment is not a single 100% version; deployment stopped safely.");
  }
  return versions[0].version_id;
}

const settingsBefore = await api("GET", `${basePath}/settings`);
const preBusinessBindings = expectedBindings.filter(([name]) => name !== "TELEGRAM_BUSINESS_UPDATES_ENABLED");
assertBindings(settingsBefore.bindings, "Pre-deploy check", [preBusinessBindings, expectedBindings]);
const observabilityBefore = JSON.stringify(settingsBefore.observability || null);

// File-bridge routes select the durable output receipt columns. Never upload
// or promote a Worker until the exact queue D1 database has the additive schema.
const queueDatabaseId = findQueueDatabaseBinding(settingsBefore.bindings);
const queueSchema = await api(
  "POST",
  `/accounts/${accountId}/d1/database/${queueDatabaseId}/query`,
  { sql: "PRAGMA table_info(telegram_jobs)" },
);
assertTelegramJobFileSchema(queueSchema);

// The authenticated Bridge heartbeat is additive and belongs only to DB.
// Apply it idempotently before promoting Worker code that writes this table.
const bridgeRuntimeMigrationSql = readFileSync(
  resolve("migrations/0006_bridge_runtime_status.sql"),
  "utf8",
);
if (!bridgeRuntimeMigrationSql.trim()) {
  throw new Error("Local Bridge runtime migration is empty; deployment stopped safely.");
}
const bridgeRuntimeMigrationResult = await api(
  "POST",
  `/accounts/${accountId}/d1/database/${queueDatabaseId}/query`,
  { sql: bridgeRuntimeMigrationSql },
);
if (
  !Array.isArray(bridgeRuntimeMigrationResult) ||
  bridgeRuntimeMigrationResult.some((statement) => statement?.success !== true)
) {
  throw new Error("Local Bridge runtime migration did not complete successfully; Worker deployment stopped safely.");
}
const bridgeRuntimeSchema = await api(
  "POST",
  `/accounts/${accountId}/d1/database/${queueDatabaseId}/query`,
  { sql: "PRAGMA table_info(bridge_runtime_status)" },
);
assertBridgeRuntimeStatusSchema(bridgeRuntimeSchema);
console.log("Local Bridge runtime heartbeat migration applied and verified on DB.");

const hubStatusMigrationSql = readFileSync(
  resolve("migrations/0007_bridge_hub_status.sql"),
  "utf8",
);
if (!hubStatusMigrationSql.trim()) {
  throw new Error("Hub pairing status migration is empty; deployment stopped safely.");
}
const hubStatusMigrationResult = await api(
  "POST",
  `/accounts/${accountId}/d1/database/${queueDatabaseId}/query`,
  { sql: hubStatusMigrationSql },
);
if (
  !Array.isArray(hubStatusMigrationResult) ||
  hubStatusMigrationResult.some((statement) => statement?.success !== true)
) {
  throw new Error("Hub pairing status migration did not complete successfully; Worker deployment stopped safely.");
}
const hubStatusSchema = await api(
  "POST",
  `/accounts/${accountId}/d1/database/${queueDatabaseId}/query`,
  { sql: "PRAGMA table_info(bridge_hub_status)" },
);
assertBridgeHubStatusSchema(hubStatusSchema);
console.log("Non-secret Hub pairing status migration applied and verified on DB.");

// Native Business schema belongs only to NATIVE_DB. Never run this additive
// migration against DB, which remains the independent legacy file-bridge store.
const nativeDatabaseId = findNativeDatabaseBinding(settingsBefore.bindings);
const nativeDatabase = await api(
  "GET",
  `/accounts/${accountId}/d1/database/${nativeDatabaseId}`,
);
if (nativeDatabase?.name !== "mr-siavash-el-ai-native-state") {
  throw new Error("NATIVE_DB does not resolve to the expected EL_AI Native database; deployment stopped safely.");
}
const nativeBookmark = await api(
  "GET",
  `/accounts/${accountId}/d1/database/${nativeDatabaseId}/time_travel/bookmark`,
);
if (typeof nativeBookmark?.bookmark !== "string" || !nativeBookmark.bookmark) {
  throw new Error("Could not capture a pre-migration NATIVE_DB bookmark; deployment stopped safely.");
}
const nativeCoreSchema = await api(
  "POST",
  `/accounts/${accountId}/d1/database/${nativeDatabaseId}/query`,
  { sql: "PRAGMA table_info(native_owner_preferences)" },
);
assertNativeCoreSchema(nativeCoreSchema);

const businessMigrationSql = readFileSync(resolve("native-migrations/0010_telegram_business.sql"), "utf8");
if (!businessMigrationSql.trim()) throw new Error("Native Business migration is empty.");
const migrationResult = await api(
  "POST",
  `/accounts/${accountId}/d1/database/${nativeDatabaseId}/query`,
  { sql: businessMigrationSql },
);
if (!Array.isArray(migrationResult) || migrationResult.some((statement) => statement?.success !== true)) {
  throw new Error("Native Business migration did not complete successfully; Worker deployment stopped safely.");
}
const businessTables = [
  "native_business_connections",
  "native_business_auto_reply_preferences",
  "native_business_auto_reply_attempts",
  "native_business_reply_drafts",
  "native_business_quick_replies",
];
for (const tableName of businessTables) {
  const columns = await api(
    "POST",
    `/accounts/${accountId}/d1/database/${nativeDatabaseId}/query`,
    { sql: "PRAGMA table_info(" + tableName + ")" },
  );
  assertNativeBusinessTable(tableName, columns);
}

const autonomyMigrationSql = readFileSync(resolve("native-migrations/0011_business_ai_autonomy.sql"), "utf8");
if (!autonomyMigrationSql.trim()) throw new Error("Native Business AI autonomy migration is empty.");
const autonomyMigrationResult = await api(
  "POST",
  `/accounts/${accountId}/d1/database/${nativeDatabaseId}/query`,
  { sql: autonomyMigrationSql },
);
if (!Array.isArray(autonomyMigrationResult) || autonomyMigrationResult.some((statement) => statement?.success !== true)) {
  throw new Error("Native Business AI autonomy migration did not complete successfully; Worker deployment stopped safely.");
}
const autonomyTables = [
  "native_business_autonomy_preferences",
  "native_business_contact_policies",
  "native_business_customer_sessions",
  "native_business_style_examples",
  "native_business_automation_logs",
];
for (const tableName of autonomyTables) {
  const columns = await api(
    "POST",
    `/accounts/${accountId}/d1/database/${nativeDatabaseId}/query`,
    { sql: "PRAGMA table_info(" + tableName + ")" },
  );
  assertNativeBusinessTable(tableName, columns);
}
console.log("Native Business migrations 0010 and 0011 applied and verified on NATIVE_DB; the pre-migration time-travel bookmark was captured.");

const schedulesBefore = await api("GET", `${basePath}/schedules`);
const cronBefore = (schedulesBefore.schedules || []).map((item) => item.cron).sort();

const deploymentsBefore = await api("GET", `${basePath}/deployments`);
const previousVersionId = activeVersion(deploymentsBefore.deployments);

const tempDir = mkdtempSync(join(tmpdir(), "el-ai-worker-"));
try {
  const outputFile = join(tempDir, "worker.js");
  const sourceFile = resolve("src/index.js");
  const build = spawnSync(
    "npx",
    ["--yes", "esbuild@0.25.12", sourceFile, "--bundle", "--format=esm", "--platform=browser", "--target=es2022", `--outfile=${outputFile}`],
    { cwd: process.cwd(), encoding: "utf8", stdio: "pipe" },
  );
  if (build.status !== 0) {
    throw new Error(`Worker bundle failed: ${(build.stderr || "esbuild failed").slice(0, 1200)}`);
  }

  const metadata = {
    main_module: "worker.js",
    compatibility_date: compatibilityDate,
    compatibility_flags: [],
    usage_model: "standard",
    keep_bindings: keepBindingTypes,
    bindings: [{ name: "TELEGRAM_BUSINESS_UPDATES_ENABLED", type: "plain_text", text: "true" }],
    annotations: {
      "workers/commit_sha": commitSha,
      "workers/repository_url": "https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_EL_AI",
      "workers/message": `GitHub Actions production deploy ${commitSha.slice(0, 7)}`,
    },
  };
  const form = new FormData();
  form.append("metadata", new Blob([JSON.stringify(metadata)], { type: "application/json" }), "metadata.json");
  form.append("worker.js", new Blob([readFileSync(outputFile)], { type: "application/javascript+module" }), "worker.js");

  const uploaded = await api("POST", `${basePath}/versions`, form);
  const versionId = uploaded?.id;
  if (!versionId) throw new Error("Cloudflare did not return a Worker version ID.");

  const version = await getUploadedVersionWithRetry(api, basePath, versionId);
  assertBindings(version.resources?.bindings, "Uploaded-version verification");

  const deploymentsImmediatelyBefore = await api("GET", `${basePath}/deployments`);
  const stillActiveVersionId = activeVersion(deploymentsImmediatelyBefore.deployments);
  if (stillActiveVersionId !== previousVersionId) {
    throw new Error("Production changed during this run; uploaded version was not promoted.");
  }

  await api("POST", `${basePath}/deployments`, {
    strategy: "percentage",
    versions: [{ version_id: versionId, percentage: 100 }],
    annotations: {
      "workers/message": `GitHub Actions deploy ${commitSha.slice(0, 7)}`,
    },
  });

  try {
    const [deploymentsAfter, settingsAfter, schedulesAfter] = await Promise.all([
      getPromotedDeploymentWithRetry(api, basePath, versionId, previousVersionId),
      api("GET", `${basePath}/settings`),
      api("GET", `${basePath}/schedules`),
    ]);
    const latest = deploymentsAfter.deployments?.[0];
    if (latest?.versions?.length !== 1 || latest.versions[0].version_id !== versionId || latest.versions[0].percentage !== 100) {
      throw new Error("Post-deploy verification failed: new version is not serving 100% traffic.");
    }
    assertBindings(settingsAfter.bindings, "Post-deploy check");
    if (settingsAfter.compatibility_date !== compatibilityDate) {
      throw new Error("Post-deploy verification failed: compatibility date changed unexpectedly.");
    }
    if (JSON.stringify(settingsAfter.observability || null) !== observabilityBefore) {
      throw new Error("Post-deploy verification failed: observability settings changed unexpectedly.");
    }
    const cronAfter = (schedulesAfter.schedules || []).map((item) => item.cron).sort();
    if (JSON.stringify(cronBefore) !== JSON.stringify(cronAfter)) {
      throw new Error("Cron schedule changed unexpectedly; investigate the deployment.");
    }

    const health = await fetch("https://mr-siavash-el-ir-bot.mrsiavashirbot.workers.dev/health", { cache: "no-store" });
    if (!health.ok) throw new Error(`Post-deploy /health check failed (HTTP ${health.status}).`);
    const readiness = await fetch("https://mr-siavash-el-ir-bot.mrsiavashirbot.workers.dev/ready", { cache: "no-store" });
    let readinessBody;
    try {
      readinessBody = await readiness.json();
    } catch {
      throw new Error("Post-deploy /ready returned a non-JSON response.");
    }
    if (!readiness.ok || readinessBody?.status !== "ready") {
      throw new Error(`Post-deploy /ready check failed (HTTP ${readiness.status}).`);
    }

    console.log(`Deployed Worker version ${versionId} for commit ${commitSha.slice(0, 7)}; bindings, compatibility date, Cron, /health and /ready verified.`);
  } catch (verificationError) {
    await api("POST", `${basePath}/deployments`, {
      strategy: "percentage",
      versions: [{ version_id: previousVersionId, percentage: 100 }],
      annotations: {
        "workers/message": `Automatic rollback after failed verification for ${commitSha.slice(0, 7)}`,
      },
    });
    const rollback = await api("GET", `${basePath}/deployments`);
    const restored = rollback.deployments?.[0]?.versions;
    if (restored?.length !== 1 || restored[0].version_id !== previousVersionId || restored[0].percentage !== 100) {
      throw new Error("Deployment verification failed and automatic rollback could not be confirmed.");
    }
    throw new Error(`Deployment verification failed; previous version was restored. ${verificationError.message}`);
  }
} finally {
  rmSync(tempDir, { recursive: true, force: true });
}
