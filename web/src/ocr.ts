const root = new URL("./runtime/", document.baseURI).href;

export async function recognize(file: File): Promise<string[]> {
  if (file.size > 5 * 1024 ** 2 || !["image/png", "image/jpeg"].includes(file.type))
    throw new Error("فقط PNG یا JPEG تا ۵ مگابایت قابل‌پردازش است.");
  const bmp = await createImageBitmap(file).catch(() => null);
  if (!bmp) throw new Error("تصویر خوانده نشد.");
  const pixels = bmp.width * bmp.height;
  bmp.close();
  if (pixels > 8_000_000) throw new Error("برای مرورگر تصویری زیر ۸ میلیون پیکسل انتخاب کنید.");
  let recognizer;
  try {
    recognizer = await (window as any).Tesseract.createWorker(["fas","eng"], 1, {
      workerPath: root + "worker.min.js",
      workerBlobURL: false,
      corePath: root + "tesseract-core-lstm.wasm.js",
      langPath: root.slice(0, -1),
      cacheMethod: "none",
      gzip: false,
    });
    const { data } = await recognizer.recognize(file);
    return data.text.split(/\r?\n/).filter((line: string) => line.trim()).slice(0, 24);
  } catch {
    throw new Error("خواندن تصویر انجام نشد. از لاگ متنی یا تصویر دیگری استفاده کنید.");
  } finally {
    await recognizer?.terminate();
  }
}
