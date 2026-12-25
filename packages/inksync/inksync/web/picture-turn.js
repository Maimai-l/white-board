// 图片的方向写在文件的哪里：照片横着存、另写一行「看的时候转 90 度」，这一行可以在 EXIF 里，也可以在 XMP 里。
//
// 浏览器都认 JPEG 里的 EXIF；PNG、WebP 里的有的认有的不认，XMP 里的都不认。服务端（Pillow）全认，给出去的缩小版、
// 导出的都是转好的。这台量的宽高和服务端的不一样，放上去就转了 90 度又压扁，所以拿不准的让服务端量。
//
// 只看有没有写、写的是不是「不用转」，不在这里转。看不懂的算拿不准。

const latin = new TextDecoder("latin1");
const DOUBTFUL = NaN; // 有这一项但是看不懂：不等于 1，也就是拿不准

const text = (bytes, from, length) => latin.decode(bytes.subarray(from, from + length));
const view = (bytes) => new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);

/** EXIF（一段 TIFF）里写的方向；没有这一项返回 undefined。 */
function inExif(bytes) {
  const tiff = text(bytes, 0, 6) === "Exif\0\0" ? bytes.subarray(6) : bytes;
  const order = text(tiff, 0, 2);
  if ((order !== "II" && order !== "MM") || tiff.length < 8) return DOUBTFUL;
  const data = view(tiff);
  const little = order === "II";
  const at = data.getUint32(4, little);
  if (at + 2 > tiff.length) return DOUBTFUL;
  const count = data.getUint16(at, little);
  for (let entry = at + 2, i = 0; i < count; i++, entry += 12) {
    if (entry + 12 > tiff.length) return DOUBTFUL;
    if (data.getUint16(entry, little) !== 0x0112) continue;
    const plain = data.getUint16(entry + 2, little) === 3 && data.getUint32(entry + 4, little) === 1;
    return plain ? data.getUint16(entry + 8, little) : DOUBTFUL;
  }
  return undefined;
}

/** XMP（一段 XML）里写的方向；没有返回 undefined。和 Pillow 找的办法一样。 */
function inXmp(bytes) {
  const found = /tiff:Orientation(?:="|>)([0-9])/.exec(latin.decode(bytes));
  return found ? Number(found[1]) : undefined;
}

function inJpeg(bytes) {
  const found = {};
  for (let at = 2; at + 4 <= bytes.length && bytes[at] === 0xff; ) {
    const marker = bytes[at + 1];
    if (marker === 0xff) {
      at += 1; // 填充
      continue;
    }
    if (marker === 0xda || marker === 0xd9) break; // 后面是像素
    const length = (bytes[at + 2] << 8) | bytes[at + 3];
    const body = bytes.subarray(at + 4, at + 2 + length);
    if (marker === 0xe1) {
      if (text(body, 0, 6) === "Exif\0\0") found.exif ??= inExif(body);
      else if (text(body, 0, 28) === "http://ns.adobe.com/xap/1.0/") found.xmp ??= inXmp(body);
    }
    at += 2 + Math.max(2, length);
  }
  return found;
}

function inPng(bytes) {
  const found = {};
  const data = view(bytes);
  // 像素后面也可以有
  for (let at = 8; at + 8 <= bytes.length; ) {
    const length = data.getUint32(at);
    const name = text(bytes, at + 4, 4);
    const body = bytes.subarray(at + 8, at + 8 + length);
    if (name === "eXIf") found.exif ??= inExif(body);
    if (name === "iTXt" || name === "tEXt" || name === "zTXt") {
      const title = text(body, 0, 80).split("\0")[0];
      const packed = name === "zTXt" || (name === "iTXt" && body[title.length + 1] === 1);
      if (title === "XML:com.adobe.xmp") found.xmp ??= packed ? DOUBTFUL : inXmp(body);
      if (title.startsWith("Raw profile type ") && !/ (icc|icm|iptc|8bim)$/.test(title)) found.xmp ??= DOUBTFUL;
    }
    at += 12 + length;
  }
  return found;
}

function inWebp(bytes) {
  const found = {};
  const data = view(bytes);
  for (let at = 12; at + 8 <= bytes.length; ) {
    const length = data.getUint32(at + 4, true);
    const name = text(bytes, at, 4);
    const body = bytes.subarray(at + 8, at + 8 + length);
    if (name === "EXIF") found.exif ??= inExif(body);
    if (name === "XMP ") found.xmp ??= inXmp(body);
    at += 8 + length + (length % 2);
  }
  return found;
}

/** 这个浏览器量的宽高信不信得过：方向写在它可能不认的地方时返回 true。``bytes`` 是整个文件。 */
export function unsureOfTurn(bytes) {
  if (bytes[0] === 0xff && bytes[1] === 0xd8) {
    const { exif, xmp } = inJpeg(bytes);
    if (exif !== undefined) return Number.isNaN(exif);
    return (xmp ?? 1) !== 1;
  }
  const png = bytes[0] === 0x89 && text(bytes, 1, 7) === "PNG\r\n\x1a\n";
  const webp = text(bytes, 0, 4) === "RIFF" && text(bytes, 8, 4) === "WEBP";
  if (!png && !webp) return false; // GIF、BMP 里没有地方写
  const { exif, xmp } = png ? inPng(bytes) : inWebp(bytes);
  return (exif ?? xmp ?? 1) !== 1;
}
