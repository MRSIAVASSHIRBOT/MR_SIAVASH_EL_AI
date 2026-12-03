const MAX_RICH_BYTES = 28_000;
const MAX_RICH_BLOCKS = 100;
const MAX_RICH_DEPTH = 8;
const MAX_RICH_TEXT_NODES = 800;
const MEDIA_FILE_ID = /^[A-Za-z0-9_-]{1,2048}$/;
const URL_SCHEMES = new Set(["http:", "https:", "tg:"]);
const RICH_TEXT_TYPES = new Set([
  "bold", "italic", "underline", "strikethrough", "spoiler", "date_time",
  "text_mention", "subscript", "superscript", "marked", "code", "custom_emoji",
  "mathematical_expression", "url", "email_address", "phone_number",
  "bank_card_number", "ton_address", "mention", "hashtag", "cashtag",
  "bot_command", "button", "anchor", "anchor_link", "reference", "reference_link",
]);
const BLOCK_TYPES = new Set([
  "paragraph", "heading", "pre", "footer", "divider", "mathematical_expression",
  "anchor", "list", "blockquote", "expandable_blockquote", "pullquote",
  "collage", "slideshow", "table", "details", "map", "buttons",
  "animation", "audio", "document", "photo", "video", "voice_note", "thinking",
]);
const MEDIA_BLOCK_FIELDS = {
  animation: ["animation", "animation"],
  audio: ["audio", "audio"],
  document: ["document", "document"],
  photo: ["photo", "photo"],
  video: ["video", "video"],
  voice_note: ["voice_note", "voice_note"],
};
const MEDIA_ALLOWED_FIELDS = {
  animation: ["type", "media", "caption", "parse_mode", "caption_entities", "show_caption_above_media", "has_spoiler", "width", "height", "duration"],
  audio: ["type", "media", "caption", "parse_mode", "caption_entities", "duration", "title", "performer"],
  document: ["type", "media", "caption", "parse_mode", "caption_entities", "disable_content_type_detection"],
  document: ["type", "media", "caption", "parse_mode", "caption_entities", "disable_content_type_detection"],
  photo: ["type", "media", "caption", "parse_mode", "caption_entities", "show_caption_above_media", "has_spoiler"],
  video: ["type", "media", "caption", "parse_mode", "caption_entities", "show_caption_above_media", "has_spoiler", "width", "height", "duration", "supports_streaming", "cover", "start_timestamp"],
  voice_note: ["type", "media", "duration"],
};
function fail(code) { throw new Error("rich_message_" + code); }
function object(value) { return value !== null && typeof value === "object" && !Array.isArray(value); }
function exactFields(value, allowed, code) {
  if (Object.keys(value).some(key => !allowed.includes(key))) fail(code);
}
function string(value, max, code, min = 1) {
  if (typeof value !== "string" || value.length < min || value.length > max || /[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/.test(value)) fail(code);
  return value;
}
function bool(value, code) { if (typeof value !== "boolean") fail(code); return value; }
function integer(value, min, max, code) {
  if (!Number.isSafeInteger(value) || value < min || value > max) fail(code);
  return value;
}
function validUrl(value, code) {
  string(value, 2048, code);
  let parsed;
  try { parsed = new URL(value); } catch { fail(code); }
  if (!URL_SCHEMES.has(parsed.protocol) || (parsed.protocol !== "tg:" && !parsed.hostname) ||
      parsed.username || parsed.password || parsed.href.length > 2048) fail(code);
  return value;
}
function validateRichText(value, depth = 0, budget = { count: 0 }) {
  if (depth > MAX_RICH_DEPTH) fail("text_depth_exceeded");
  budget.count += 1;
  if (budget.count > MAX_RICH_TEXT_NODES) fail("text_nodes_exceeded");
  if (typeof value === "string") return string(value, 8000, "text_invalid", 0);
  if (Array.isArray(value)) {
    if (value.length > 200) fail("text_array_too_large");
    return value.map(item => validateRichText(item, depth + 1, budget));
  }
  if (!object(value) || typeof value.type !== "string" || !RICH_TEXT_TYPES.has(value.type)) fail("text_entity_invalid");
  const type = value.type;
  const textTypes = new Set([
    "bold", "italic", "underline", "strikethrough", "spoiler", "subscript",
    "superscript", "marked", "code", "url", "email_address", "phone_number",
    "bank_card_number", "ton_address", "mention", "hashtag", "cashtag",
    "bot_command", "anchor_link", "reference", "reference_link", "text_mention",
  ]);
  if (textTypes.has(type)) {
    const allowed = {
      url: ["type", "text", "url"],
      email_address: ["type", "text", "email_address"],
      phone_number: ["type", "text", "phone_number"],
      bank_card_number: ["type", "text", "bank_card_number"],
      ton_address: ["type", "text", "address"],
      mention: ["type", "text", "username"],
      hashtag: ["type", "text", "hashtag"],
      cashtag: ["type", "text", "cashtag"],
      bot_command: ["type", "text", "bot_command"],
      anchor_link: ["type", "text", "anchor_name"],
      reference: ["type", "text", "name"],
      reference_link: ["type", "text", "reference_name"],
      text_mention: ["type", "text", "user"],
    }[type] || ["type", "text"];
    exactFields(value, allowed, "text_fields_invalid");
    const result = { type, text: validateRichText(value.text, depth + 1, budget) };
    const field = allowed[2];
    if (field) {
      if (field === "user") {
        if (!object(value.user) || !Number.isSafeInteger(value.user.id) || value.user.id <= 0) fail("text_mention_user_invalid");
        result.user = { id: value.user.id };
      } else {
        const fieldValue = string(value[field], field === "url" ? 2048 : 256, "text_entity_value_invalid", field === "anchor_name" ? 0 : 1);
        result[field] = field === "url" ? validUrl(fieldValue, "text_url_invalid") : fieldValue;
      }
    }
    return result;
  }
  const allowedByType = {
    date_time: ["type", "text", "unix_time", "date_time_format"],
    custom_emoji: ["type", "custom_emoji_id", "alternative_text"],
    mathematical_expression: ["type", "expression"],
    button: ["type", "button"],
    anchor: ["type", "name"],
  };
  const allowed = allowedByType[type];
  exactFields(value, allowed, "text_entity_fields_invalid");
  if (type === "date_time") return {
    type, text: validateRichText(value.text, depth + 1, budget),
    unix_time: integer(value.unix_time, -62135596800, 253402300799, "date_time_invalid"),
    ...(value.date_time_format === undefined ? {} : { date_time_format: string(value.date_time_format, 128, "date_time_format_invalid") }),
  };
  if (type === "custom_emoji") return {
    type, custom_emoji_id: string(value.custom_emoji_id, 64, "custom_emoji_id_invalid"),
    alternative_text: string(value.alternative_text, 32, "custom_emoji_alt_invalid"),
  };
  if (type === "mathematical_expression") return { type, expression: string(value.expression, 4000, "math_invalid") };
  if (type === "anchor") return { type, name: string(value.name, 128, "anchor_invalid") };
  return { type, button: validateRichButton(value.button, depth + 1, budget) };
}
function validateRichButton(value, depth, budget) {
  if (!object(value)) fail("button_invalid");
  const targets = ["url", "callback_data", "web_app", "login_url", "switch_inline_query",
    "switch_inline_query_current_chat", "switch_inline_query_chosen_chat", "copy_text", "disabled"];
  const set = targets.filter(key => value[key] !== undefined);
  if (set.length !== 1) fail("button_target_ambiguous");
  exactFields(value, ["text", "style", ...targets], "button_fields_invalid");
  const result = { text: validateRichText(value.text, depth + 1, budget) };
  if (value.style !== undefined) {
    if (!["danger", "success", "primary", "link"].includes(value.style)) fail("button_style_invalid");
    if (value.style === "link" && value.callback_data === undefined) fail("button_link_style_invalid");
    result.style = value.style;
  }
  const target = set[0];
  if (target === "url") result.url = validUrl(value.url, "button_url_invalid");
  else if (target === "callback_data") {
    const data = string(value.callback_data, 64, "callback_data_invalid");
    if (new TextEncoder().encode(data).byteLength > 64) fail("callback_data_too_large");
    result.callback_data = data;
  } else if (target === "switch_inline_query" || target === "switch_inline_query_current_chat") {
    result[target] = string(value[target], 256, "inline_query_invalid", 0);
  } else if (target === "login_url") {
    if (!object(value.login_url) || typeof value.login_url.url !== "string") fail("login_url_invalid");
    result.login_url = { ...value.login_url, url: validUrl(value.login_url.url, "login_url_invalid") };
  } else if (target === "web_app") {
    if (!object(value.web_app) || typeof value.web_app.url !== "string") fail("web_app_invalid");
    result.web_app = { ...value.web_app, url: validUrl(value.web_app.url, "web_app_invalid") };
  } else if (target === "copy_text") {
    if (!object(value.copy_text)) fail("copy_text_invalid");
    result.copy_text = { text: string(value.copy_text.text, 256, "copy_text_invalid") };
  } else if (target === "disabled") {
    if (value.disabled !== true) fail("disabled_button_invalid");
    result.disabled = true;
  } else {
    if (!object(value.switch_inline_query_chosen_chat)) fail("chosen_chat_invalid");
    result.switch_inline_query_chosen_chat = { ...value.switch_inline_query_chosen_chat };
  }
  return result;
}
function validateEntities(value, code) {
  if (!Array.isArray(value) || value.length > 100) fail(code);
  return value.map(item => {
    if (!object(item) || typeof item.type !== "string" || !Number.isSafeInteger(item.offset) ||
        !Number.isSafeInteger(item.length) || item.offset < 0 || item.length < 1 ||
        Object.keys(item).some(key => !["type", "offset", "length", "url", "user", "language", "custom_emoji_id"].includes(key))) fail(code);
    return item;
  });
}
function validateInputMedia(value, expectedType) {
  if (!object(value) || value.type !== expectedType) fail("media_type_invalid");
  const allowed = MEDIA_ALLOWED_FIELDS[expectedType];
  exactFields(value, allowed, "media_fields_invalid");
  const media = string(value.media, 2048, "media_file_id_invalid");
  if (!MEDIA_FILE_ID.test(media) || /^(https?:|attach:\/\/)/i.test(media)) fail("media_upload_not_supported");
  const output = { type: expectedType, media };
  if (value.caption !== undefined) output.caption = string(value.caption, 1024, "media_caption_invalid", 0);
  if (value.parse_mode !== undefined) {
    if (!["HTML", "Markdown", "MarkdownV2"].includes(value.parse_mode)) fail("media_parse_mode_invalid");
    output.parse_mode = value.parse_mode;
  }
  if (value.caption_entities !== undefined) {
    if (value.parse_mode !== undefined) fail("media_caption_entities_conflict");
    output.caption_entities = validateEntities(value.caption_entities, "media_caption_entities_invalid");
  }
  if (["animation", "photo", "video"].includes(expectedType)) {
    for (const key of ["show_caption_above_media", "has_spoiler"]) if (value[key] !== undefined) output[key] = bool(value[key], "media_boolean_invalid");
  }
  if (["animation", "video"].includes(expectedType)) {
    for (const key of ["width", "height"]) if (value[key] !== undefined) output[key] = integer(value[key], 1, 100000, "media_dimension_invalid");
  }
  if (["animation", "video", "audio", "voice_note"].includes(expectedType) && value.duration !== undefined) {
    output.duration = integer(value.duration, 1, 100000, "media_duration_invalid");
  }
  if (expectedType === "audio") {
    for (const key of ["title", "performer"]) if (value[key] !== undefined) output[key] = string(value[key], 256, "audio_metadata_invalid", 0);
  }
  if (expectedType === "document" && value.disable_content_type_detection !== undefined) {
    output.disable_content_type_detection = bool(value.disable_content_type_detection, "media_boolean_invalid");
  }
  if (expectedType === "video") {
    if (value.supports_streaming !== undefined) output.supports_streaming = bool(value.supports_streaming, "media_boolean_invalid");
    if (value.start_timestamp !== undefined) output.start_timestamp = integer(value.start_timestamp, 0, 2147483647, "video_start_invalid");
  }
  return output;
}
function validateCaption(value, depth, budget) {
  if (!object(value)) fail("caption_invalid");
  exactFields(value, ["text", "credit"], "caption_fields_invalid");
  if (!Object.hasOwn(value, "text")) fail("caption_text_missing");
  return {
    text: validateRichText(value.text, depth + 1, budget),
    ...(value.credit === undefined ? {} : { credit: validateRichText(value.credit, depth + 1, budget) }),
  };
}
function validateBlocks(value, depth, budget, state) {
  if (!Array.isArray(value) || value.length < 1 || value.length > MAX_RICH_BLOCKS) fail("blocks_invalid");
  return value.map(block => validateBlock(block, depth + 1, budget, state));
}
function validateBlock(block, depth, budget, state) {
  if (depth > MAX_RICH_DEPTH || ++state.blockCount > MAX_RICH_BLOCKS) fail("block_limit_exceeded");
  if (!object(block) || typeof block.type !== "string" || !BLOCK_TYPES.has(block.type)) fail("block_type_invalid");
  const type = block.type;
  const simpleText = new Set(["paragraph", "heading", "pre", "footer"]);
  if (simpleText.has(type)) {
    exactFields(block, type === "heading" ? ["type", "text", "size"] : type === "pre" ? ["type", "text", "language"] : ["type", "text"], "block_fields_invalid");
    if (!Object.hasOwn(block, "text")) fail("block_text_missing");
    const out = { type, text: validateRichText(block.text, depth + 1, budget) };
    if (type === "heading") out.size = integer(block.size, 1, 6, "heading_size_invalid");
    if (type === "pre" && block.language !== undefined) out.language = string(block.language, 64, "pre_language_invalid");
    return out;
  }
  if (type === "divider") { exactFields(block, ["type"], "block_fields_invalid"); return { type }; }
  if (type === "mathematical_expression") {
    exactFields(block, ["type", "expression"], "block_fields_invalid");
    return { type, expression: string(block.expression, 6000, "math_invalid") };
  }
  if (type === "anchor") {
    exactFields(block, ["type", "name"], "block_fields_invalid");
    return { type, name: string(block.name, 128, "anchor_invalid") };
  }
  if (["blockquote", "expandable_blockquote"].includes(type)) {
    exactFields(block, ["type", "blocks", "credit"], "block_fields_invalid");
    return { type, blocks: validateBlocks(block.blocks, depth + 1, budget, state), ...(block.credit === undefined ? {} : { credit: validateRichText(block.credit, depth + 1, budget) }) };
  }
  if (type === "pullquote") {
    exactFields(block, ["type", "text", "credit"], "block_fields_invalid");
    return { type, text: validateRichText(block.text, depth + 1, budget), ...(block.credit === undefined ? {} : { credit: validateRichText(block.credit, depth + 1, budget) }) };
  }
  if (["collage", "slideshow"].includes(type)) {
    exactFields(block, ["type", "blocks", "caption"], "block_fields_invalid");
    const nested = validateBlocks(block.blocks, depth + 1, budget, state);
    if (nested.some(item => !["photo", "video", "animation"].includes(item.type))) fail("media_layout_block_invalid");
    return { type, blocks: nested, ...(block.caption === undefined ? {} : { caption: validateCaption(block.caption, depth + 1, budget) }) };
  }
  if (type === "list") {
    exactFields(block, ["type", "items"], "block_fields_invalid");
    if (!Array.isArray(block.items) || block.items.length < 1 || block.items.length > 100) fail("list_items_invalid");
    return { type, items: block.items.map(item => {
      if (!object(item)) fail("list_item_invalid");
      exactFields(item, ["blocks", "has_checkbox", "is_checked", "value", "type"], "list_item_fields_invalid");
      const out = { blocks: validateBlocks(item.blocks, depth + 1, budget, state) };
      if (item.has_checkbox !== undefined) out.has_checkbox = bool(item.has_checkbox, "list_checkbox_invalid");
      if (item.is_checked !== undefined) {
        if (item.has_checkbox !== true || item.is_checked !== true) fail("list_checked_invalid");
        out.is_checked = true;
      }
      if (item.value !== undefined) out.value = integer(item.value, 0, 1000000, "list_value_invalid");
      if (item.type !== undefined) {
        if (!["a", "A", "i", "I", "1"].includes(item.type)) fail("list_type_invalid");
        out.type = item.type;
      }
      return out;
    }) };
  }
  if (type === "table") {
    exactFields(block, ["type", "cells", "is_bordered", "is_striped", "is_compact", "caption"], "block_fields_invalid");
    if (!Array.isArray(block.cells) || block.cells.length < 1 || block.cells.length > 50) fail("table_rows_invalid");
    const cells = block.cells.map(row => {
      if (!Array.isArray(row) || row.length < 1 || row.length > 20) fail("table_cells_invalid");
      return row.map(cell => {
        if (!object(cell)) fail("table_cell_invalid");
        exactFields(cell, ["text", "is_header", "colspan", "rowspan", "align", "valign"], "table_cell_fields_invalid");
        const out = {};
        if (cell.text !== undefined) out.text = validateRichText(cell.text, depth + 1, budget);
        if (cell.is_header !== undefined) { if (cell.is_header !== true) fail("table_header_invalid"); out.is_header = true; }
        if (cell.colspan !== undefined) out.colspan = integer(cell.colspan, 1, 20, "table_span_invalid");
        if (cell.rowspan !== undefined) out.rowspan = integer(cell.rowspan, 1, 50, "table_span_invalid");
        if (cell.align !== undefined) { if (!["left", "center", "right"].includes(cell.align)) fail("table_align_invalid"); out.align = cell.align; }
        if (cell.valign !== undefined) { if (!["top", "middle", "bottom"].includes(cell.valign)) fail("table_valign_invalid"); out.valign = cell.valign; }
        return out;
      });
    });
    const out = { type, cells };
    for (const key of ["is_bordered", "is_striped", "is_compact"]) if (block[key] !== undefined) out[key] = bool(block[key], "table_boolean_invalid");
    if (block.caption !== undefined) out.caption = validateRichText(block.caption, depth + 1, budget);
    return out;
  }
  if (type === "details") {
    exactFields(block, ["type", "summary", "blocks", "is_open"], "block_fields_invalid");
    const out = { type, summary: validateRichText(block.summary, depth + 1, budget), blocks: validateBlocks(block.blocks, depth + 1, budget, state) };
    if (block.is_open !== undefined) { if (block.is_open !== true) fail("details_open_invalid"); out.is_open = true; }
    return out;
  }
  if (type === "map") {
    exactFields(block, ["type", "location", "zoom", "width", "height", "caption"], "block_fields_invalid");
    const location = block.location;
    if (!object(location) || !Number.isFinite(location.latitude) || location.latitude < -90 || location.latitude > 90 ||
        !Number.isFinite(location.longitude) || location.longitude < -180 || location.longitude > 180) fail("map_location_invalid");
    const out = { type, location: { latitude: location.latitude, longitude: location.longitude } };
    if (block.zoom !== undefined) out.zoom = integer(block.zoom, 0, 24, "map_zoom_invalid");
    const width = block.width === undefined ? 0 : integer(block.width, 0, 10000, "map_width_invalid");
    const height = block.height === undefined ? 0 : integer(block.height, 0, 10000, "map_height_invalid");
    if (width + height > 10000 || (width && height && Math.max(width, height) / Math.min(width, height) > 20)) fail("map_dimensions_invalid");
    if (block.width !== undefined) out.width = width;
    if (block.height !== undefined) out.height = height;
    if (block.caption !== undefined) out.caption = validateCaption(block.caption, depth + 1, budget);
    return out;
  }
  if (type === "buttons") {
    exactFields(block, ["type", "buttons", "align"], "block_fields_invalid");
    if (!Array.isArray(block.buttons) || block.buttons.length < 1 || block.buttons.length > 8) fail("buttons_count_invalid");
    const out = { type, buttons: block.buttons.map(button => validateRichButton(button, depth + 1, budget)) };
    if (block.align !== undefined) { if (!["left", "center", "right"].includes(block.align)) fail("buttons_align_invalid"); out.align = block.align; }
    return out;
  }
  if (MEDIA_BLOCK_FIELDS[type]) {
    const [field, expectedMedia] = MEDIA_BLOCK_FIELDS[type];
    exactFields(block, ["type", field, "caption", "has_spoiler"], "media_block_fields_invalid");
    const out = { type, [field]: validateInputMedia(block[field], expectedMedia) };
    if (block.caption !== undefined) out.caption = validateCaption(block.caption, depth + 1, budget);
    if (block.has_spoiler !== undefined) { if (!["animation", "photo", "video"].includes(type)) fail("media_spoiler_not_supported"); out.has_spoiler = bool(block.has_spoiler, "media_spoiler_invalid"); }
    return out;
  }
  if (type === "thinking") {
    if (!state.allowThinking) fail("thinking_block_only_allowed_in_draft");
    exactFields(block, ["type", "text"], "block_fields_invalid");
    return { type, text: validateRichText(block.text, depth + 1, budget) };
  }
  fail("unsupported_block");
}
function normalizeRichMedia(value) {
  if (!Array.isArray(value) || value.length > 20) fail("media_list_invalid");
  return value.map(item => {
    if (!object(item)) fail("media_item_invalid");
    exactFields(item, ["id", "media"], "media_item_fields_invalid");
    const id = string(item.id, 64, "media_id_invalid");
    if (!/^[A-Za-z0-9_-]+$/.test(id)) fail("media_id_invalid");
    if (!object(item.media) || typeof item.media.type !== "string" || !Object.hasOwn(MEDIA_ALLOWED_FIELDS, item.media.type)) fail("media_item_type_invalid");
    return { id, media: validateInputMedia(item.media, item.media.type) };
  });
}
export function normalizeNativeRichMessage(input, options = {}) {
  if (!object(input)) fail("input_invalid");
  exactFields(input, ["html", "markdown", "blocks", "media", "is_rtl", "skip_entity_detection"], "input_fields_invalid");
  const bodyKeys = ["html", "markdown", "blocks"].filter(key => Object.hasOwn(input, key));
  if (bodyKeys.length !== 1) fail("body_ambiguous");
  const bodyKey = bodyKeys[0];
  const output = {};
  if (bodyKey === "html" || bodyKey === "markdown") output[bodyKey] = string(input[bodyKey], MAX_RICH_BYTES, "body_invalid");
  else output.blocks = validateBlocks(input.blocks, 0, { count: 0 }, { blockCount: 0, allowThinking: options.allowThinking === true });
  if (input.media !== undefined) {
    if (bodyKey === "blocks") fail("media_requires_html_or_markdown");
    output.media = normalizeRichMedia(input.media);
  }
  if (input.is_rtl !== undefined) output.is_rtl = bool(input.is_rtl, "rtl_invalid");
  if (input.skip_entity_detection !== undefined) output.skip_entity_detection = bool(input.skip_entity_detection, "entity_detection_invalid");
  const size = new TextEncoder().encode(JSON.stringify(output)).byteLength;
  if (size > MAX_RICH_BYTES) fail("payload_too_large");
  return output;
}
