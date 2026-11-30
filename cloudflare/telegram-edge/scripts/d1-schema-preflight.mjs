import { appendFileSync } from "node:fs";
import {
  findQueueDatabaseBinding,
  missingTelegramJobFileColumns,
  telegramJobsColumnsFromQuery,
} from "./d1-schema.mjs";

const accountId = process.env.CLOUDFLARE_ACCOUNT_ID;
const apiToken = process.env.CLOUDFLARE_API_TOKEN;
const workerName = "mr-siavash-el-ir-bot";

if (!accountId || !/^[a-f0-9]{32}$/i.test(accountId)) {
  throw new Error("CLOUDFLARE_ACCOUNT_ID is missing or malformed.");
}
if (!apiToken) throw new Error("CLOUDFLARE_API_TOKEN is not configured.");

async function api(method, path, body) {
  let response;
  try {
    response = await fetch(`https://api.cloudflare.com/client/v4${path}`, {
      method,
      headers: {
        Authorization: `Bearer ${apiToken}`,
        ...(body ? { "content-type": "application/json" } : {}),
      },
      body: body ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new Error("Cloudflare schema preflight request failed.");
  }
  let payload;
  try {
    payload = await response.json();
  } catch {
    throw new Error(`Cloudflare schema preflight returned non-JSON (HTTP ${response.status}).`);
  }
  if (!response.ok || payload.success !== true) {
    const code = payload.errors?.[0]?.code;
    throw new Error(
      `Cloudflare schema preflight failed (HTTP ${response.status}${code ? `, code ${code}` : ""}).`,
    );
  }
  return payload.result;
}

function setOutput(name, value) {
  const outputPath = process.env.GITHUB_OUTPUT;
  if (outputPath) appendFileSync(outputPath, `${name}=${value}\\n`, { encoding: "utf8", mode: 0o600 });
}

const settings = await api(
  "GET",
  `/accounts/${accountId}/workers/scripts/${workerName}/settings`,
);
const queueDatabaseId = findQueueDatabaseBinding(settings.bindings);
const queryResult = await api(
  "POST",
  `/accounts/${accountId}/d1/database/${queueDatabaseId}/query`,
  { sql: "PRAGMA table_info(telegram_jobs)" },
);
const columns = telegramJobsColumnsFromQuery(queryResult);
const missing = missingTelegramJobFileColumns(columns);

if (missing.length) {
  setOutput("ready", "false");
  console.log(
    "::warning::Production Worker deployment was skipped safely. " +
    `The DB binding is missing telegram_jobs columns: ${missing.join(", ")}. ` +
    "Apply migration 0003_bridge_file_output.sql through the separately approved D1 migration procedure.",
  );
} else {
  setOutput("ready", "true");
  console.log("Production D1 file-output schema is ready; Worker deployment may proceed.");
}
