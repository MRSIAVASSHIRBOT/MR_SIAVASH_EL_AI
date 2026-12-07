export const WHISPER_MODEL = "@cf/openai/whisper";
export const MAX_TRANSCRIPTION_AUDIO_BYTES = 2_000_000;
export const MAX_TRANSCRIPT_CHARS = 3_500;

function normalizeTranscript(value) {
  if (typeof value !== "string") return "";
  return value
    .replace(/\r\n?/g, "\n")
    .replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/g, "")
    .trim()
    .slice(0, MAX_TRANSCRIPT_CHARS);
}

/**
 * Transcribe bounded Telegram audio through the configured Workers AI binding.
 * The caller is responsible for explicit consent and owner/chat authorization.
 */
export async function transcribeAudioBuffer(env, bytes, options = {}) {
  if (!(bytes instanceof Uint8Array) || bytes.byteLength < 1) {
    throw new Error("transcription_audio_invalid");
  }
  if (bytes.byteLength > MAX_TRANSCRIPTION_AUDIO_BYTES) {
    throw new Error("transcription_audio_too_large");
  }

  let result;
  if (typeof options.runWhisper === "function") {
    result = await options.runWhisper(bytes);
  } else {
    if (!env?.AI || typeof env.AI.run !== "function") {
      throw new Error("workers_ai_not_configured");
    }
    result = await env.AI.run(WHISPER_MODEL, {
      audio: Array.from(bytes),
    });
  }

  const rawText = typeof result === "string" ? result : result?.text;
  const text = normalizeTranscript(rawText);
  if (!text) throw new Error("transcription_result_empty");
  return text;
}
