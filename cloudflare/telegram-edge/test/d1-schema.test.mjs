import test from "node:test";
import assert from "node:assert/strict";
import {
  assertBridgeHubStatusSchema,
  assertBridgeRuntimeStatusSchema,
  assertTelegramJobFileSchema,
  findQueueDatabaseBinding,
  missingTelegramJobFileColumns,
  telegramJobsColumnsFromQuery,
} from "../scripts/d1-schema.mjs";

const completeColumns = [
  "job_id",
  "update_id",
  "chat_id",
  "telegram_user_id",
  "payload_ciphertext",
  "state",
  "lease_until",
  "lease_token_hash",
  "attempts",
  "created_at",
  "updated_at",
  "quarantined_at",
  "quarantine_reason",
  "output_delivered_at",
  "output_sha256",
];

function queryResult(names) {
  return [{
    success: true,
    results: names.map((name, cid) => ({ cid, name, type: "INTEGER" })),
  }];
}

test("D1 schema parser reads the exact telegram_jobs column names", () => {
  const columns = telegramJobsColumnsFromQuery(queryResult(completeColumns));
  assert.equal(columns.has("output_delivered_at"), true);
  assert.equal(columns.has("output_sha256"), true);
});

test("D1 schema gate accepts the additive file-output migration", () => {
  assert.equal(assertTelegramJobFileSchema(queryResult(completeColumns)), true);
});

test("D1 schema gate identifies both missing file-output columns", () => {
  const columns = telegramJobsColumnsFromQuery(
    queryResult(completeColumns.filter(name => !name.startsWith("output_"))),
  );
  assert.deepEqual(missingTelegramJobFileColumns(columns), [
    "output_delivered_at",
    "output_sha256",
  ]);
  assert.throws(
    () => assertTelegramJobFileSchema(queryResult(completeColumns.filter(name => !name.startsWith("output_")))),
    /0003_bridge_file_output\.sql/,
  );
});

test("D1 schema gate fails closed for absent or malformed queue tables", () => {
  assert.throws(() => telegramJobsColumnsFromQuery([]), /unexpected query result/);
  assert.throws(
    () => telegramJobsColumnsFromQuery([{ success: false, results: [] }]),
    /could not read telegram_jobs columns/,
  );
  assert.throws(
    () => telegramJobsColumnsFromQuery([{ success: true, results: [{ cid: 0 }] }]),
    /malformed column metadata/,
  );
});

test("Bridge heartbeat schema gate accepts the additive DB migration", () => {
  assert.equal(assertBridgeRuntimeStatusSchema(queryResult(["id", "last_seen_at"])), true);
});

test("Bridge heartbeat schema gate fails closed when the table is missing or incomplete", () => {
  assert.throws(
    () => assertBridgeRuntimeStatusSchema(queryResult([])),
    /0006_bridge_runtime_status\.sql/,
  );
  assert.throws(
    () => assertBridgeRuntimeStatusSchema(queryResult(["id"])),
    /last_seen_at/,
  );
  assert.throws(
    () => assertBridgeRuntimeStatusSchema([{ success: false, results: [] }]),
    /could not read bridge_runtime_status columns/,
  );
});

test("Hub pairing status schema gate accepts the additive DB migration", () => {
  assert.equal(
    assertBridgeHubStatusSchema(queryResult(["id", "status", "scopes_json", "checked_at"])),
    true,
  );
});

test("Hub pairing status schema gate fails closed for missing or incomplete tables", () => {
  assert.throws(
    () => assertBridgeHubStatusSchema(queryResult([])),
    /0007_bridge_hub_status\\.sql/,
  );
  assert.throws(
    () => assertBridgeHubStatusSchema(queryResult(["id", "status"])),
    /scopes_json, checked_at/,
  );
  assert.throws(
    () => assertBridgeHubStatusSchema([{ success: false, results: [] }]),
    /could not read bridge_hub_status columns/,
  );
});

test("queue schema lookup uses only the exact DB binding, never NATIVE_DB", () => {
  const bindings = [
    { name: "NATIVE_DB", type: "d1", id: "4cb156b8-2c80-41a4-afe8-8966b04515cc" },
    { name: "DB", type: "d1", id: "2caf5405-9da6-48c0-b92f-d79ed40f2915" },
  ];
  assert.equal(
    findQueueDatabaseBinding(bindings),
    "2caf5405-9da6-48c0-b92f-d79ed40f2915",
  );
});

test("queue schema lookup rejects missing, ambiguous and malformed DB bindings", () => {
  assert.throws(() => findQueueDatabaseBinding([]), /missing or ambiguous/);
  assert.throws(
    () => findQueueDatabaseBinding([
      { name: "DB", type: "d1", id: "2caf5405-9da6-48c0-b92f-d79ed40f2915" },
      { name: "DB", type: "d1", id: "2caf5405-9da6-48c0-b92f-d79ed40f2915" },
    ]),
    /missing or ambiguous/,
  );
  assert.throws(
    () => findQueueDatabaseBinding([{ name: "DB", type: "d1", id: "not-a-uuid" }]),
    /identifier is invalid/,
  );
});
