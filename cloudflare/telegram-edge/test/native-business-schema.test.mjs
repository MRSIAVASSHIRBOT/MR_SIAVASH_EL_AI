import assert from "node:assert/strict";
import test from "node:test";

import {
  assertNativeBusinessTable,
  assertNativeCoreSchema,
  d1ColumnNames,
  findNativeDatabaseBinding,
  NATIVE_BUSINESS_REQUIRED_COLUMNS,
} from "../scripts/native-business-schema.mjs";

function pragma(...columns) {
  return [{
    success: true,
    results: columns.map((name, cid) => ({ cid, name, type: "TEXT" })),
  }];
}

test("Native D1 binding resolves only the dedicated NATIVE_DB binding", () => {
  const id = "4cb156b8-2c80-41a4-afe8-8966b04515cc";
  assert.equal(findNativeDatabaseBinding([
    { name: "DB", type: "d1", id: "2caf5405-9da6-48c0-b92f-d79ed40f2915" },
    { name: "NATIVE_DB", type: "d1", database_id: id },
  ]), id);
});

test("Native D1 binding rejects missing, ambiguous and malformed database identifiers", () => {
  assert.throws(() => findNativeDatabaseBinding([]), /missing or ambiguous/);
  assert.throws(() => findNativeDatabaseBinding([
    { name: "NATIVE_DB", type: "d1", id: "11111111-1111-1111-1111-111111111111" },
    { name: "NATIVE_DB", type: "d1", id: "22222222-2222-2222-2222-222222222222" },
  ]), /missing or ambiguous/);
  assert.throws(() => findNativeDatabaseBinding([
    { name: "NATIVE_DB", type: "d1", id: "not-a-database-id" },
  ]), /identifier is invalid/);
});

test("Native core schema check refuses a non-EL_AI database", () => {
  assert.equal(assertNativeCoreSchema(pragma("owner_scope", "response_style", "updated_at")), true);
  assert.throws(() => assertNativeCoreSchema(pragma("id", "value")), /not the expected EL_AI Native database/);
});

test("Every Business migration table is verified against its required columns", () => {
  for (const [tableName, columns] of Object.entries(NATIVE_BUSINESS_REQUIRED_COLUMNS)) {
    assert.equal(assertNativeBusinessTable(tableName, pragma(...columns)), true);
    assert.throws(
      () => assertNativeBusinessTable(tableName, pragma(...columns.slice(0, -1))),
      new RegExp("incomplete for " + tableName),
    );
  }
});

test("D1 schema parser rejects failed, malformed and duplicate column responses", () => {
  assert.throws(() => d1ColumnNames([], "sample"), /unexpected query result/);
  assert.throws(() => d1ColumnNames([{ success: false, results: [] }], "sample"), /could not read columns/);
  assert.throws(() => d1ColumnNames(pragma("id", "id"), "sample"), /malformed column metadata/);
});
