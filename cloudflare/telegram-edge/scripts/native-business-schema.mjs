export const NATIVE_BUSINESS_REQUIRED_COLUMNS = Object.freeze({
  native_business_connections: [
    "connection_id",
    "business_user_id",
    "user_chat_id",
    "connected_at",
    "updated_at",
    "last_update_id",
    "is_enabled",
    "rights_json",
  ],
  native_business_auto_reply_preferences: [
    "owner_scope",
    "enabled",
    "reply_ciphertext",
    "cooldown_seconds",
    "ai_suggestions_enabled",
    "auto_read_enabled",
    "updated_at",
  ],
  native_business_auto_reply_attempts: [
    "connection_id",
    "customer_chat_hash",
    "last_update_id",
    "attempted_at",
    "outcome",
  ],
  native_business_reply_drafts: [
    "draft_id",
    "owner_scope",
    "update_id",
    "payload_ciphertext",
    "status",
    "expires_at",
    "created_at",
    "updated_at",
  ],
  native_business_quick_replies: [
    "owner_scope",
    "shortcut_key",
    "text_ciphertext",
    "created_at",
    "updated_at",
  ],
  native_business_autonomy_preferences: [
    "owner_scope",
    "autonomy_level",
    "style_learning_enabled",
    "updated_at",
  ],
  native_business_contact_policies: [
    "connection_id",
    "customer_chat_hash",
    "policy",
    "updated_at",
  ],
  native_business_customer_sessions: [
    "connection_id",
    "customer_chat_hash",
    "context_ciphertext",
    "last_update_id",
    "disclosure_sent",
    "updated_at",
    "expires_at",
  ],
  native_business_style_examples: [
    "owner_scope",
    "sample_id",
    "sample_ciphertext",
    "created_at",
    "expires_at",
  ],
  native_business_automation_logs: [
    "log_id",
    "connection_id",
    "customer_chat_hash",
    "update_id",
    "outcome",
    "reason_code",
    "model_id",
    "created_at",
    "expires_at",
  ],
});

export function findNativeDatabaseBinding(bindings) {
  if (!Array.isArray(bindings)) {
    throw new Error("Worker settings did not expose a binding inventory.");
  }
  const matches = bindings.filter((binding) =>
    binding && binding.name === "NATIVE_DB" && binding.type === "d1"
  );
  if (matches.length !== 1) {
    throw new Error("The dedicated NATIVE_DB D1 binding is missing or ambiguous; deployment stopped safely.");
  }
  const databaseId = matches[0].database_id || matches[0].id;
  if (
    typeof databaseId !== "string" ||
    !/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/i.test(databaseId)
  ) {
    throw new Error("The NATIVE_DB D1 binding identifier is invalid; deployment stopped safely.");
  }
  return databaseId;
}

export function d1ColumnNames(queryResult, tableName) {
  if (!Array.isArray(queryResult) || queryResult.length !== 1) {
    throw new Error("D1 schema preflight returned an unexpected query result for " + tableName + ".");
  }
  const statement = queryResult[0];
  if (!statement || statement.success !== true || !Array.isArray(statement.results)) {
    throw new Error("D1 schema preflight could not read columns for " + tableName + ".");
  }
  const columns = statement.results.map((row) => row?.name);
  if (columns.some((name) => typeof name !== "string" || !name) || new Set(columns).size !== columns.length) {
    throw new Error("D1 schema preflight returned malformed column metadata for " + tableName + ".");
  }
  return new Set(columns);
}

export function assertNativeCoreSchema(queryResult) {
  const columns = d1ColumnNames(queryResult, "native_owner_preferences");
  const required = ["owner_scope", "response_style", "updated_at"];
  const missing = required.filter((column) => !columns.has(column));
  if (missing.length) {
    throw new Error("NATIVE_DB is not the expected EL_AI Native database; missing columns: " + missing.join(", ") + ".");
  }
  return true;
}

export function assertNativeBusinessTable(tableName, queryResult) {
  const required = NATIVE_BUSINESS_REQUIRED_COLUMNS[tableName];
  if (!required) throw new Error("Unknown Native Business table in schema preflight.");
  const columns = d1ColumnNames(queryResult, tableName);
  const missing = required.filter((column) => !columns.has(column));
  if (missing.length) {
    throw new Error("NATIVE_DB Business migration is incomplete for " + tableName + "; missing columns: " + missing.join(", ") + ".");
  }
  return true;
}
