// 照片的方向写在哪（picture-turn.js）：浏览器和服务端对不上的，要让服务端量大小。
// 真的图片、真的浏览器在 tests/e2e/test_pictures.py。

import assert from "node:assert/strict";
import { test } from "node:test";

import { unsureOfTurn } from "../../packages/inksync/inksync/web/picture-turn.js";

const bytes = (...parts) => Uint8Array.from(parts.flatMap((part) => (typeof part === "string" ? [...Buffer.from(part, "latin1")] : [...part])));
const big = (value, size = 4) => Array.from({ length: size }, (_, i) => (value >>> (8 * (size - 1 - i))) & 255);
const little = (value, size = 4) => big(value, size).reverse();

/** 只有一项的 EXIF；``turn`` 是 null 时那一项不是方向。 */
function exif(turn, order = little, type = 3) {
  const tag = turn === null ? 0x010f : 0x0112;
  return bytes(order === little ? "II" : "MM", order(42, 2), order(8), order(1, 2), order(tag, 2), order(type, 2), order(1), order(turn || 1, 2), [0, 0], order(0));
}
const xmp = (turn, inside = false) => (inside ? `<x><tiff:Orientation>${turn}</tiff:Orientation></x>` : `<x tiff:Orientation="${turn}"/>`);

const segment = (marker, body) => bytes([0xff, marker], big(body.length + 2, 2), body);
const jpeg = (...segments) => bytes([0xff, 0xd8], segment(0xe0, bytes("JFIF\0")), ...segments, segment(0xda, bytes("..")), "pixels", [0xff, 0xd9]);
const jpegExif = (...args) => segment(0xe1, bytes("Exif\0\0", exif(...args)));
const jpegXmp = (turn) => segment(0xe1, bytes("http://ns.adobe.com/xap/1.0/\0", xmp(turn)));

const chunk = (name, body) => bytes(big(body.length), name, body, big(0));
const png = (...chunks) => bytes("\x89PNG\r\n\x1a\n", chunk("IHDR", big(0)), ...chunks, chunk("IEND", ""));
const itxt = (turn, packed = 0) => chunk("iTXt", bytes("XML:com.adobe.xmp\0", [packed, 0], "\0\0", xmp(turn)));

const part = (name, body) => bytes(name, little(body.length), body, body.length % 2 ? [0] : []);
const webp = (...parts) => bytes("RIFF", little(0), "WEBP", part("VP8L", bytes("odd")), ...parts);

const TRUSTED = {
  "a photo from a phone": jpeg(jpegExif(6)),
  "a photo from a camera that writes the other byte order": jpeg(jpegExif(6, big)),
  "a photo with both, where EXIF wins everywhere": jpeg(jpegExif(6), jpegXmp(3)),
  "a photo the right way up": jpeg(jpegExif(1), jpegXmp(6)),
  "a photo without any of it": jpeg(),
  "a photo with an editor's XMP": jpeg(jpegExif(null), jpegXmp(1)),
  "a screenshot of the Mac": png(chunk("eXIf", exif(null)), itxt(1), chunk("IDAT", "pixels")),
  "a plain PNG": png(chunk("IDAT", "pixels")),
  "a WebP the right way up": webp(part("EXIF", exif(1)), part("XMP ", bytes(xmp(1)))),
  "a GIF": bytes("GIF89a......"),
  "a BMP": bytes("BM.........."),
};

const UNSURE = {
  "a photo with the turn only in XMP": jpeg(jpegXmp(6)),
  "a photo with EXIF that does not say, and XMP that does": jpeg(jpegExif(null), jpegXmp(8)),
  "a photo with a turn of the wrong type": jpeg(jpegExif(6, little, 4)),
  "a photo with EXIF cut short": jpeg(segment(0xe1, bytes("Exif\0\0II*\0"))),
  "a PNG with EXIF": png(chunk("eXIf", exif(6)), chunk("IDAT", "pixels")),
  "a PNG with EXIF after the pixels": png(chunk("IDAT", "pixels"), chunk("eXIf", exif(3, big))),
  "a PNG with XMP": png(itxt(6)),
  "a PNG with packed XMP": png(itxt(1, 1)),
  "a PNG written by ImageMagick": png(chunk("zTXt", "Raw profile type exif\0\0packed")),
  "a WebP with EXIF": webp(part("EXIF", exif(6))),
  "a WebP with EXIF as in a JPEG": webp(part("EXIF", bytes("Exif\0\0", exif(6)))),
  "a WebP with XMP": webp(part("XMP ", bytes(xmp(6, true)))),
};

for (const [what, body] of Object.entries(TRUSTED)) test(`${what} is measured by the browser`, () => assert.equal(unsureOfTurn(body), false));
for (const [what, body] of Object.entries(UNSURE)) test(`${what} is measured by the server`, () => assert.equal(unsureOfTurn(body), true));

test("a file cut anywhere does not stop the page", () => {
  for (const body of [...Object.values(TRUSTED), ...Object.values(UNSURE)]) {
    for (let at = 0; at < body.length; at++) unsureOfTurn(body.subarray(0, at));
  }
});
