/**
 * html2pptx_convert.js - HTML → 可编辑 PPTX 转换器
 *
 * 将 Design Agent 生成的 HTML 文件转换为原生可编辑 PPTX。
 * 使用 cheerio 解析 HTML DOM，pptxgenjs 生成原生 shapes。
 *
 * 用法: node scripts/html2pptx_convert.js --input-dir <dir> --output <file> [--topic <name>]
 */

const fs = require("fs");
const path = require("path");
const PptxGenJS = require("pptxgenjs");
const cheerio = require("cheerio");

// ========== 参数解析 ==========
function parseArgs() {
  const args = process.argv.slice(2);
  const opts = { inputDir: "", output: "", topic: "Presentation", width: 1280, height: 720 };
  for (let i = 0; i < args.length; i += 2) {
    if (args[i] === "--input-dir") opts.inputDir = args[i + 1];
    else if (args[i] === "--output") opts.output = args[i + 1];
    else if (args[i] === "--topic") opts.topic = args[i + 1];
    else if (args[i] === "--width") opts.width = parseInt(args[i + 1], 10);
    else if (args[i] === "--height") opts.height = parseInt(args[i + 1], 10);
  }
  return opts;
}

// ========== HTML 解析 ==========

/**
 * 从 HTML 字符串中提取颜色值（转为 HEX）
 */
function parseColor(colorStr) {
  if (!colorStr || colorStr === "transparent" || colorStr === "inherit") return null;

  // 已经是 HEX
  if (/^#[0-9a-fA-F]{3,8}$/.test(colorStr.trim())) {
    let hex = colorStr.trim();
    if (hex.length === 4) hex = "#" + hex[1] + hex[1] + hex[2] + hex[2] + hex[3] + hex[3];
    return hex.replace("#", "");
  }

  // rgb/rgba
  const rgbMatch = colorStr.match(/rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)/);
  if (rgbMatch) {
    const r = parseInt(rgbMatch[1], 10).toString(16).padStart(2, "0");
    const g = parseInt(rgbMatch[2], 10).toString(16).padStart(2, "0");
    const b = parseInt(rgbMatch[3], 10).toString(16).padStart(2, "0");
    return `${r}${g}${b}`;
  }

  return null;
}

/**
 * 从 CSS 样式字符串中提取属性
 */
function parseStyle(styleStr) {
  if (!styleStr) return {};
  const result = {};
  styleStr.split(";").forEach((part) => {
    const [key, val] = part.split(":").map((s) => (s || "").trim());
    if (key && val) result[key] = val;
  });
  return result;
}

/**
 * 将 px 值转换为 pt（1px ≈ 0.75pt）
 */
function pxToPt(pxStr) {
  const px = parseFloat(pxStr);
  return isNaN(px) ? 14 : Math.round(px * 0.75);
}

/**
 * 将 px 转换为英寸（基于 96 DPI）
 */
function pxToInch(pxStr, maxDim) {
  const px = parseFloat(pxStr);
  if (isNaN(px)) return 0;
  return px / 96;
}

/**
 * 提取元素的纯文本内容（递归）
 */
function extractText($el) {
  // 移除 script/style 标签
  $el.find("script, style").remove();
  return $el.text().trim();
}

/**
 * 从 HTML 文件中提取幻灯片元素
 */
function parseHtmlSlide(htmlContent, slideWidth, slideHeight) {
  const $ = cheerio.load(htmlContent);
  const elements = [];

  // 提取背景色
  let bgColor = null;
  const rootEl = $("body").first();
  if (rootEl.length) {
    const rootStyle = parseStyle(rootEl.attr("style") || "");
    bgColor = parseColor(rootStyle.background || rootStyle["background-color"]);
  }
  // 也检查第一个 div
  if (!bgColor) {
    const firstDiv = $("div").first();
    if (firstDiv.length) {
      const divStyle = parseStyle(firstDiv.attr("style") || "");
      bgColor = parseColor(divStyle.background || divStyle["background-color"]);
    }
  }

  // 遍历所有包含文本的元素
  const processedTexts = new Set();

  $("h1, h2, h3, h4, h5, h6, p, span, li, td, th, a, div, label").each(function () {
    const $el = $(this);
    const text = extractText($el.clone().children("h1, h2, h3, h4, h5, h6, p, div, span, li, td").remove());

    if (!text || text.length < 1) return;

    // 避免重复处理（子元素已处理则跳过父元素）
    const textKey = text.substring(0, 50);
    if (processedTexts.has(textKey)) return;
    processedTexts.add(textKey);

    const style = parseStyle($el.attr("style") || "");
    const tagName = this.tagName.toLowerCase();

    // 计算字体大小
    let fontSize = 14;
    if (style["font-size"]) {
      fontSize = pxToPt(style["font-size"]);
    } else if (tagName === "h1") fontSize = 28;
    else if (tagName === "h2") fontSize = 22;
    else if (tagName === "h3") fontSize = 18;
    else if (tagName === "h4") fontSize = 16;

    // 计算位置
    let x = 0.5,
      y = 0.5,
      w = 9,
      h = 0.5;
    if (style.position === "absolute") {
      if (style.left) x = pxToInch(style.left, slideWidth);
      if (style.top) y = pxToInch(style.top, slideHeight);
      if (style.width) w = pxToInch(style.width, slideWidth);
      if (style.height) h = pxToInch(style.height, slideHeight);
    } else {
      // 对于非绝对定位元素，使用流式布局位置
      y = elements.length * 0.6 + 0.5; // 简单的垂直堆叠
    }

    // 边界检查
    x = Math.max(0, Math.min(x, 9.5));
    y = Math.max(0, Math.min(y, 7));
    w = Math.max(0.5, Math.min(w, 10 - x));
    h = Math.max(0.3, Math.min(h, 7.5 - y));

    const textColor = parseColor(style.color) || "FFFFFF";
    const isBold =
      style["font-weight"] === "bold" ||
      parseInt(style["font-weight"]) >= 700 ||
      ["h1", "h2", "h3"].includes(tagName);

    elements.push({
      type: "text",
      text: text.substring(0, 500), // 限制长度
      x,
      y,
      w,
      h,
      fontSize,
      color: textColor,
      bold: isBold,
    });
  });

  // 提取图片
  $("img").each(function () {
    const $el = $(this);
    const src = $el.attr("src") || "";
    if (!src) return;

    const style = parseStyle($el.attr("style") || "");
    let x = 0.5,
      y = 0.5,
      w = 4,
      h = 3;

    if (style.position === "absolute" || style.left || style.top) {
      if (style.left) x = pxToInch(style.left, slideWidth);
      if (style.top) y = pxToInch(style.top, slideHeight);
      if (style.width) w = pxToInch(style.width, slideWidth);
      if (style.height) h = pxToInch(style.height, slideHeight);
    }

    // 边界检查
    x = Math.max(0, Math.min(x, 9.5));
    y = Math.max(0, Math.min(y, 7));
    w = Math.max(0.5, Math.min(w, 10 - x));
    h = Math.max(0.3, Math.min(h, 7.5 - y));

    elements.push({ type: "image", src, x, y, w, h });
  });

  return { bgColor, elements };
}

// ========== PPTX 生成 ==========

async function convertHtmlToPptx(inputDir, outputPath, topic, slideWidth, slideHeight) {
  // 收集 HTML 文件
  const htmlFiles = fs
    .readdirSync(inputDir)
    .filter((f) => /^page_\d+\.html$/.test(f))
    .sort();

  if (htmlFiles.length === 0) {
    console.error("未找到 HTML 文件");
    process.exit(1);
  }

  console.error(`找到 ${htmlFiles.length} 个 HTML 文件`);

  const pptx = new PptxGenJS();
  pptx.layout = "LAYOUT_16x9";
  pptx.author = "PPT Agent";
  pptx.title = topic;

  // 幻灯片尺寸（英寸）
  const inchW = slideWidth / 96;
  const inchH = slideHeight / 96;

  for (let i = 0; i < htmlFiles.length; i++) {
    const htmlPath = path.join(inputDir, htmlFiles[i]);
    const htmlContent = fs.readFileSync(htmlPath, "utf-8");

    console.error(`转换 ${htmlFiles[i]}...`);

    const { bgColor, elements } = parseHtmlSlide(htmlContent, slideWidth, slideHeight);
    const slide = pptx.addSlide();

    // 设置背景
    if (bgColor) {
      slide.background = { color: bgColor };
    } else {
      slide.background = { color: "1A1A2E" }; // 默认深色背景
    }

    // 添加元素
    for (const el of elements) {
      try {
        if (el.type === "text") {
          slide.addText(el.text, {
            x: el.x,
            y: el.y,
            w: el.w,
            h: el.h,
            fontSize: el.fontSize,
            color: el.color,
            bold: el.bold,
            valign: "top",
            wrap: true,
          });
        } else if (el.type === "image") {
          // 处理图片路径
          let imgPath = el.src;
          // file:/// 协议 → 本地路径
          if (imgPath.startsWith("file:///")) {
            imgPath = decodeURIComponent(imgPath.replace("file:///", ""));
            if (process.platform === "win32") {
              imgPath = imgPath.replace(/\//g, "\\");
            }
          }
          // 相对路径 → 绝对路径
          if (!path.isAbsolute(imgPath) && !imgPath.startsWith("http")) {
            imgPath = path.resolve(inputDir, imgPath);
          }

          if (imgPath.startsWith("http")) {
            // 网络图片
            slide.addImage({ path: imgPath, x: el.x, y: el.y, w: el.w, h: el.h });
          } else if (fs.existsSync(imgPath)) {
            // 本地图片
            const imgData = fs.readFileSync(imgPath);
            const ext = path.extname(imgPath).toLowerCase().replace(".", "");
            const mimeType = ext === "jpg" || ext === "jpeg" ? "image/jpeg" : `image/${ext}`;
            slide.addImage({
              data: `data:${mimeType};base64,${imgData.toString("base64")}`,
              x: el.x,
              y: el.y,
              w: el.w,
              h: el.h,
            });
          } else {
            console.error(`  图片不存在: ${imgPath}`);
          }
        }
      } catch (err) {
        console.error(`  元素添加失败: ${err.message}`);
      }
    }

    console.error(`  ✓ ${elements.length} 个元素`);
  }

  // 保存 PPTX
  await pptx.writeFile({ fileName: outputPath });

  // 输出结果到 stdout（JSON 格式，供 Python 读取）
  console.log(JSON.stringify({ pages: htmlFiles.length, output: outputPath }));
}

// ========== 主入口 ==========
async function main() {
  const opts = parseArgs();

  if (!opts.inputDir || !opts.output) {
    console.error("用法: node html2pptx_convert.js --input-dir <dir> --output <file> [--topic <name>] [--width 1280] [--height 720]");
    process.exit(1);
  }

  if (!fs.existsSync(opts.inputDir)) {
    console.error(`输入目录不存在: ${opts.inputDir}`);
    process.exit(1);
  }

  await convertHtmlToPptx(opts.inputDir, opts.output, opts.topic, opts.width, opts.height);
}

main().catch((err) => {
  console.error(`转换失败: ${err.message}`);
  process.exit(1);
});
