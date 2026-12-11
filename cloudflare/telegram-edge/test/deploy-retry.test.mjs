import assert from "node:assert/strict";
import test from "node:test";

import { getPromotedDeploymentWithRetry, getUploadedVersionWithRetry } from "../scripts/deploy-retry.mjs";

test("retries only the transient 100146 read-after-upload response", async () => {
  let calls = 0;
  const delays = [];
  const result = await getUploadedVersionWithRetry(async (method, path) => {
    calls += 1;
    assert.equal(method, "GET");
    assert.equal(path, "/accounts/example/workers/scripts/bot/versions/version-123");
    if (calls < 3) throw new Error("Cloudflare API GET failed (HTTP 404, code 100146).");
    return { id: "version-123", resources: { bindings: [] } };
  }, "/accounts/example/workers/scripts/bot", "version-123", {
    sleep: async (milliseconds) => delays.push(milliseconds),
  });

  assert.equal(result.id, "version-123");
  assert.equal(calls, 3);
  assert.deepEqual(delays, [1000, 2000]);
});

test("does not retry unrelated Cloudflare API failures", async () => {
  let calls = 0;
  await assert.rejects(
    () => getUploadedVersionWithRetry(async () => {
      calls += 1;
      throw new Error("Cloudflare API GET failed (HTTP 403, code 10000).");
    }, "/accounts/example/workers/scripts/bot", "version-123", {
      sleep: async () => assert.fail("unexpected retry"),
    }),
    /HTTP 403, code 10000/,
  );
  assert.equal(calls, 1);
});

test("stops after the configured bounded number of transient retries", async () => {
  let calls = 0;
  const delays = [];
  await assert.rejects(
    () => getUploadedVersionWithRetry(async () => {
      calls += 1;
      throw new Error("Cloudflare API GET failed (HTTP 404, code 100146).");
    }, "/accounts/example/workers/scripts/bot", "version-123", {
      attempts: 3,
      sleep: async (milliseconds) => delays.push(milliseconds),
    }),
    /HTTP 404, code 100146/,
  );
  assert.equal(calls, 3);
  assert.deepEqual(delays, [1000, 2000]);
});


test("retries deployment read-back while the previous 100% version is still visible", async () => {
  let calls = 0;
  const delays = [];
  const result = await getPromotedDeploymentWithRetry(async (method, path) => {
    calls += 1;
    assert.equal(method, "GET");
    assert.equal(path, "/accounts/example/workers/scripts/bot/deployments");
    return {
      deployments: [{
        versions: [{
          version_id: calls < 3 ? "previous-version" : "new-version",
          percentage: 100,
        }],
      }],
    };
  }, "/accounts/example/workers/scripts/bot", "new-version", "previous-version", {
    sleep: async (milliseconds) => delays.push(milliseconds),
  });

  assert.equal(result.deployments[0].versions[0].version_id, "new-version");
  assert.equal(calls, 3);
  assert.deepEqual(delays, [1000, 2000]);
});

test("does not overwrite an unexpected concurrent Worker deployment", async () => {
  let calls = 0;
  await assert.rejects(
    () => getPromotedDeploymentWithRetry(async () => {
      calls += 1;
      return { deployments: [{ versions: [{ version_id: "third-version", percentage: 100 }] }] };
    }, "/accounts/example/workers/scripts/bot", "new-version", "previous-version", {
      sleep: async () => assert.fail("unexpected retry"),
    }),
    /unexpected version/,
  );
  assert.equal(calls, 1);
});

test("stops after bounded retries if Cloudflare keeps reporting the previous version", async () => {
  let calls = 0;
  const delays = [];
  await assert.rejects(
    () => getPromotedDeploymentWithRetry(async () => {
      calls += 1;
      return { deployments: [{ versions: [{ version_id: "previous-version", percentage: 100 }] }] };
    }, "/accounts/example/workers/scripts/bot", "new-version", "previous-version", {
      attempts: 3,
      sleep: async (milliseconds) => delays.push(milliseconds),
    }),
    /previous version is still reported at 100%/,
  );
  assert.equal(calls, 3);
  assert.deepEqual(delays, [1000, 2000]);
});
