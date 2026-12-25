// 这台刚选的照片缩小一份就地画：几千万像素的原图解开要几百 MB，断线时贴十几张，iPad 会把页面关掉。

/**
 * 长边超过 ``side`` 的缩小，返回新的一份（Blob）；本来就不大、缩不成时返回 null，用原图。
 * ``type`` 是原图的格式：JPEG 没有透明，照样存成 JPEG，别的存成 PNG。
 */
export async function shrunk(img, side, type = "") {
  const k = side / Math.max(img.naturalWidth, img.naturalHeight);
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
