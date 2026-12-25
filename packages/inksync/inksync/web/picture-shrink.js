// 这台刚选的照片缩小一份就地画：几千万像素的原图解开要几百 MB，断线时贴十几张，iPad 会把页面关掉。

// 一张图按「尺码」分档：一般就是长边；很长的（长边超过短边的 4/3）按总像素折算，等于同样多像素的 4:3 照片的长边。
// 只按长边限制的话，1170×16000 的长截图缩到长边 4096 只剩 300 宽，字都糊了；按总像素限制，占的内存还是不超过
// 同一档的一张方图。服务端 pictureworker.py 的 view_scale 用同一个算法
const SHAPE = 3 / 4;
// 最长的一边不超过这么多：浏览器的画布和显卡贴图到这里为止。和 pictureworker.py 的 MAX_VIEW_SIDE 一样
const MAX_VIEW_SIDE = 16384;

/** 宽 ``w`` 高 ``h`` 的图是多大的尺码。 */
export function spanOf(w, h) {
  return Math.min(Math.max(w, h), Math.sqrt((w * h) / SHAPE));
}

/** 缩到尺码 ``span`` 要乘多少，不放大。 */
export function viewScale(w, h, span) {
  return Math.min(1, span / spanOf(w, h), MAX_VIEW_SIDE / Math.max(w, h));
}

/**
 * 尺码（spanOf）超过 ``span`` 的缩小，返回新的一份（Blob）；本来就不大、缩不成时返回 null，用原图。
 * ``type`` 是原图的格式：JPEG 没有透明，照样存成 JPEG，别的存成 PNG。
 */
export async function shrunk(img, span, type = "") {
  const k = viewScale(img.naturalWidth, img.naturalHeight, span);
  if (k >= 1) return null;
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(img.naturalWidth * k));
  canvas.height = Math.max(1, Math.round(img.naturalHeight * k));
  try {
    canvas.getContext("2d").drawImage(img, 0, 0, canvas.width, canvas.height);
    const small = await new Promise((resolve) => canvas.toBlob(resolve, type === "image/jpeg" ? type : "image/png", 0.9));
    if (!small) console.warn("picture-shrink 缩不成，先用原图");
    return small;
  } catch (err) {
    console.warn("picture-shrink 缩不成，先用原图", err);
    return null;
  } finally {
    canvas.width = canvas.height = 0; // Safari 要这样才马上还内存
  }
}
