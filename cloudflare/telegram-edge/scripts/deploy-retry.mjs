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
