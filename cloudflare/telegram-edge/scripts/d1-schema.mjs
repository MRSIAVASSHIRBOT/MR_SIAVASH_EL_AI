export const REQUIRED_TELEGRAM_JOB_FILE_COLUMNS = Object.freeze([
  "output_delivered_at",
  "output_sha256",
]);

export function findQueueDatabaseBinding(bindings) {
  if (!Array.isArray(bindings)) {
    throw new Error("Worker settings did not expose a binding inventory.");
  }
  const matches = bindings.filter(binding =>
    binding &&
    binding.name === "DB" &&
    binding.type === "d1"
  );
  if (matches.length !== 1) {
    throw new Error("The production DB D1 binding is missing or ambiguous; deployment stopped safely.");
  }
  const databaseId = matches[0].id;
  if (
    typeof databaseId !== "string" ||
    !/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/i.test(databaseId)
  ) {
    throw new Error("The production DB D1 binding identifier is invalid; deployment stopped safely.");
  }
  return databaseId;
}

export function d1ColumnNamesFromQuery(queryResult, tableName) {
  if (!Array.isArray(queryResult) || queryResult.length !== 1) {
    throw new Error("D1 schema preflight returned an unexpected query result for " + tableName + ".");
  }
  const statement = queryResult[0];
  if (!statement || statement.success !== true || !Array.isArray(statement.results)) {
    throw new Error("D1 schema preflight could not read " + tableName + " columns.");
  }
  const columns = statement.results.map(row => row?.name);
  if (columns.some(name => typeof name !== "string" || !name) || new Set(columns).size !== columns.length) {
    throw new Error("D1 schema preflight returned malformed column metadata for " + tableName + ".");
  }
  return new Set(columns);
}

export function telegramJobsColumnsFromQuery(queryResult) {
  return d1ColumnNamesFromQuery(queryResult, "telegram_jobs");
}

export function assertBridgeRuntimeStatusSchema(queryResult) {
  const columns = d1ColumnNamesFromQuery(queryResult, "bridge_runtime_status");
  const required = ["id", "last_seen_at"];
  const missing = required.filter(column => !columns.has(column));
  if (missing.length) {
    throw new Error(
      "Production D1 is missing bridge_runtime_status columns: " + missing.join(", ") + ". " +
      "Apply cloudflare/telegram-edge/migrations/0006_bridge_runtime_status.sql before deploying this Worker.",
    );
  }
  return true;
}

export function assertBridgeHubStatusSchema(queryResult) {
  const columns = d1ColumnNamesFromQuery(queryResult, "bridge_hub_status");
  const required = ["id", "status", "scopes_json", "checked_at"];
  const missing = required.filter(column => !columns.has(column));
  if (missing.length) {
    throw new Error(
      "Production D1 is missing bridge_hub_status columns: " + missing.join(", ") + ". " +
      "Apply cloudflare/telegram-edge/migrations/0007_bridge_hub_status.sql before deploying this Worker.",
    );
  }
  return true;
}

export function missingTelegramJobFileColumns(columns) {
  if (!(columns instanceof Set)) {
    throw new TypeError("D1 column inventory must be a Set.");
  }
  return REQUIRED_TELEGRAM_JOB_FILE_COLUMNS.filter(column => !columns.has(column));
}

export function assertTelegramJobFileSchema(queryResult) {
  const columns = telegramJobsColumnsFromQuery(queryResult);
  const missing = missingTelegramJobFileColumns(columns);
  if (missing.length) {
    throw new Error(
      `Production D1 is missing required telegram_jobs columns: ${missing.join(", ")}. ` +
      "Apply cloudflare/telegram-edge/migrations/0003_bridge_file_output.sql before deploying this Worker.",
    );
  }
  return true;
}
