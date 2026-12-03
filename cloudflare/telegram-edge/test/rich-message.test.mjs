import assert from "node:assert/strict";
import test from "node:test";

import { normalizeNativeRichMessage } from "../src/rich_message.js";

test("normalizes each supported top-level rich message format", () => {
  assert.deepEqual(normalizeNativeRichMessage({ html: "<b>متن</b>", is_rtl: true }), { html: "<b>متن</b>", is_rtl: true });
  assert.deepEqual(normalizeNativeRichMessage({ markdown: "**متن**", skip_entity_detection: true }), { markdown: "**متن**", skip_entity_detection: true });
  const result = normalizeNativeRichMessage({ blocks: [
    { type: "heading", size: 2, text: [{ type: "bold", text: "گزارش" }] },
    { type: "paragraph", text: "توضیحات" },
    { type: "table", cells: [[{ text: "عنوان", is_header: true }], [{ text: "مقدار" }]], is_bordered: true },
    { type: "details", summary: "جزئیات", blocks: [{ type: "paragraph", text: "متن تکمیلی" }] },
    { type: "buttons", buttons: [{ text: "بازگشت", callback_data: "elai:menu" }] },
  ] });
  assert.equal(result.blocks.length, 5);
});

test("supports nested rich blocks, media blocks and file-ID media references", () => {
  const result = normalizeNativeRichMessage({
    blocks: [
      { type: "collage", blocks: [
        { type: "photo", photo: { type: "photo", media: "telegram-photo-file-id" }, caption: { text: "تصویر" } },
        { type: "video", video: { type: "video", media: "telegram-video-file-id", supports_streaming: true } },
      ] },
      { type: "audio", audio: { type: "audio", media: "telegram-audio-file-id", duration: 30 } },
      { type: "voice_note", voice_note: { type: "voice_note", media: "telegram-voice-file-id", duration: 5 } },
      { type: "document", document: { type: "document", media: "telegram-document-file-id", disable_content_type_detection: true }, caption: { text: "سند" } },
    ],
  });
  assert.equal(result.blocks[0].blocks.length, 2);
  assert.equal(result.blocks[2].voice_note.type, "voice_note");
  assert.equal(result.blocks[3].document.disable_content_type_detection, true);
  assert.equal(result.blocks[3].caption.text, "سند");
});

test("supports HTML and Markdown media maps without direct upload or URL fetch", () => {
  const result = normalizeNativeRichMessage({
    html: '<img src="tg://photo?id=hero"/>',
    media: [{ id: "hero", media: { type: "photo", media: "telegram-photo-file-id" } }],
  });
  assert.equal(result.media[0].id, "hero");
  assert.throws(() => normalizeNativeRichMessage({
    html: "x", media: [{ id: "hero", media: { type: "photo", media: "https://example.test/a.jpg" } }],
  }), /media_upload_not_supported/);
});

test("rejects ambiguous bodies, unknown keys, unsafe media URLs and invalid blocks", () => {
  assert.throws(() => normalizeNativeRichMessage({ html: "x", markdown: "y" }), /body_ambiguous/);
  assert.throws(() => normalizeNativeRichMessage({ html: "x", unsafe: true }), /input_fields_invalid/);
  assert.throws(() => normalizeNativeRichMessage({ blocks: [{ type: "heading", text: "x", size: 99 }] }), /heading_size_invalid/);
  assert.throws(() => normalizeNativeRichMessage({ blocks: [{ type: "paragraph", text: "x", html: "<script/>" }] }), /block_fields_invalid/);
  assert.throws(() => normalizeNativeRichMessage({ blocks: [{ type: "thinking", text: "در حال پردازش" }] }), /thinking_block_only_allowed_in_draft/);
  assert.doesNotThrow(() => normalizeNativeRichMessage({ blocks: [{ type: "thinking", text: "در حال پردازش" }] }, { allowThinking: true }));
});

test("validates map bounds, table spans and button targets", () => {
  assert.throws(() => normalizeNativeRichMessage({ blocks: [{ type: "map", location: { latitude: 0, longitude: 0 }, width: 10000, height: 10000 }] }), /map_dimensions_invalid/);
  assert.throws(() => normalizeNativeRichMessage({ blocks: [{ type: "table", cells: [[{ text: "x", colspan: 21 }]] }] }), /table_span_invalid/);
  assert.throws(() => normalizeNativeRichMessage({ blocks: [{ type: "buttons", buttons: [{ text: "غلط", url: "javascript:alert(1)" }] }] }), /button_url_invalid/);
});
