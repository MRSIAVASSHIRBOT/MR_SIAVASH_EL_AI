/**
 * Cloudflare may briefly return 100146 when a just-uploaded Worker version
 * is read back. Retry only that specific read-after-write race; never mask
 * permission, validation, or unrelated API failures.
 */
export async function getUploadedVersionWithRetry(api, basePath, versionId, options = {}) {
  const attempts = options.attempts ?? 8;
  const sleep = options.sleep ?? ((milliseconds) => new Promise((resolve) => setTimeout(resolve, milliseconds)));
  if (typeof api !== "function" || typeof basePath !== "string" || typeof versionId !== "string" ||
      !Number.isSafeInteger(attempts) || attempts < 1 || attempts > 12 || typeof sleep !== "function") {
    throw new TypeError("Invalid Worker version retry configuration.");
  }

  for (let attempt = 0; attempt < attempts; attempt += 1) {
    try {
      return await api("GET", `${basePath}/versions/${versionId}`);
    } catch (error) {
      const isVersionNotVisibleYet = /HTTP 404, code 100146/.test(String(error?.message || error));
      if (!isVersionNotVisibleYet || attempt === attempts - 1) throw error;
      const delayMs = Math.min(1000 * (attempt + 1), 5000);
      console.warn(`Uploaded Worker version is not visible yet; retrying read-back (${attempt + 1}/${attempts}) after ${delayMs}ms.`);
      await sleep(delayMs);
    }
  }

  throw new Error("Uploaded Worker version could not be verified after bounded retries.");
}


/**
 * Cloudflare deployment promotion can be eventually consistent. Retry only
 * while the previous 100% deployment is still visible, or while the expected
 * version is visible but its 100% allocation has not propagated yet.
 */
export async function getPromotedDeploymentWithRetry(
  api,
  basePath,
  expectedVersionId,
  previousVersionId,
  options = {},
) {
  const attempts = options.attempts ?? 8;
  const sleep = options.sleep ?? ((milliseconds) => new Promise((resolve) => setTimeout(resolve, milliseconds)));
  if (
    typeof api !== "function" ||
    typeof basePath !== "string" ||
    typeof expectedVersionId !== "string" ||
    typeof previousVersionId !== "string" ||
    expectedVersionId === previousVersionId ||
    !Number.isSafeInteger(attempts) ||
    attempts < 1 ||
    attempts > 12 ||
    typeof sleep !== "function"
  ) {
    throw new TypeError("Invalid Worker deployment retry configuration.");
  }

  let lastState = "deployment list was empty";
  for (let attempt = 0; attempt < attempts; attempt += 1) {
    const result = await api("GET", `${basePath}/deployments`);
    const deployments = result?.deployments || [];
    const versions = deployments[0]?.versions || [];
    const active = versions.length === 1 ? versions[0] : null;

    if (
      active?.version_id === expectedVersionId &&
      active.percentage === 100
    ) {
      return result;
    }

    const stillPrevious =
      active?.version_id === previousVersionId && active.percentage === 100;
    const expectedNotFullyAllocated =
      active?.version_id === expectedVersionId && active.percentage !== 100;
    if (!stillPrevious && !expectedNotFullyAllocated && deployments.length > 0) {
      throw new Error("Worker deployment changed to an unexpected version; refusing to overwrite it.");
    }

    lastState = stillPrevious
      ? "previous version is still reported at 100%"
      : expectedNotFullyAllocated
        ? "new version allocation is not yet 100%"
        : "deployment list is not yet visible";

    if (attempt === attempts - 1) break;
    const delayMs = Math.min(1000 * (attempt + 1), 5000);
    console.warn(`Worker deployment read-back is not final yet (${attempt + 1}/${attempts}); retrying after ${delayMs}ms.`);
    await sleep(delayMs);
  }

  throw new Error(`Worker deployment promotion could not be verified after bounded retries: ${lastState}.`);
}
