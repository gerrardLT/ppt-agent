/**
 * coordinate_scraper.js — 浏览器端坐标刮取器
 * 
 * 在 Playwright page.evaluate() 中注入执行。
 * 使用 window.getComputedStyle() + getBoundingClientRect() 精确提取
 * 每个可见元素的计算样式和位置，输出结构化 JSON。
 * 
 * 调用方式: const elements = await page.evaluate(scrapePage)
 * 或在 page.evaluate() 中直接内联此函数。
 */

function scrapePage(rootSelector) {
  const rootEl = rootSelector
    ? document.querySelector(rootSelector)
    : document.querySelector('[style*="width:1280px"]') || document.body.firstElementChild || document.body;

  if (!rootEl) return { error: 'No root element found', elements: [], bgColor: '#FFFFFF', rootWidth: 1280, rootHeight: 720 };

  const rootRect = rootEl.getBoundingClientRect();
  const PX_TO_INCH = 1 / 96;
  const results = [];
  let domOrder = 0;

  // ---- Color parsing helpers ----
  function parseRgb(str) {
    if (!str || str === 'transparent' || str === 'rgba(0, 0, 0, 0)') return null;
    const m = str.match(/rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*(?:,\s*([\d.]+))?\)/);
    if (!m) return null;
    const r = parseInt(m[1]).toString(16).padStart(2, '0');
    const g = parseInt(m[2]).toString(16).padStart(2, '0');
    const b = parseInt(m[3]).toString(16).padStart(2, '0');
    const a = m[4] !== undefined ? parseFloat(m[4]) : 1;
    return { hex: (r + g + b).toUpperCase(), alpha: a };
  }

  function parseBoxShadow(str) {
    if (!str || str === 'none') return null;
    // Match: offsetX offsetY blur spread color
    const m = str.match(/(-?[\d.]+)px\s+(-?[\d.]+)px\s+([\d.]+)px\s+(?:[\d.]+px\s+)?rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*(?:,\s*([\d.]+))?\)/);
    if (!m) return null;
    const x = parseFloat(m[1]);
    const y = parseFloat(m[2]);
    const blur = parseFloat(m[3]);
    const r = parseInt(m[4]).toString(16).padStart(2, '0');
    const g = parseInt(m[5]).toString(16).padStart(2, '0');
    const b = parseInt(m[6]).toString(16).padStart(2, '0');
    const a = m[7] !== undefined ? parseFloat(m[7]) : 1;
    return { x, y, blur, color: (r + g + b).toUpperCase(), alpha: a };
  }

  function parseBorder(style) {
    const w = parseFloat(style.borderTopWidth);
    const s = style.borderTopStyle;
    const c = parseRgb(style.borderTopColor);
    if (w > 0 && s && s !== 'none' && c) {
      return { width: w, color: c.hex, alpha: c.alpha, style: s };
    }
    return null;
  }

  // ---- Check if element has direct text content (not just child text) ----
  function getDirectText(node) {
    let text = '';
    for (const child of node.childNodes) {
      if (child.nodeType === 3) { // TEXT_NODE
        text += child.textContent;
      }
    }
    // Normalize whitespace: collapse multiple spaces/newlines
    return text.replace(/\s+/g, ' ').trim();
  }

  function getFullText(node) {
    // Get all visible text including children
    const clone = node.cloneNode(true);
    clone.querySelectorAll('script, style, svg').forEach(el => el.remove());
    // Normalize: collapse all whitespace/newlines to single space
    // HTML textContent preserves formatting whitespace which causes
    // python-pptx to create extra paragraphs when splitting on \n
    return clone.textContent.replace(/\s+/g, ' ').trim();
  }

  // ---- Check if element is a leaf text container ----
  function isTextLeaf(node, style) {
    const directText = getDirectText(node);
    if (!directText) return false;
    // Check if all child elements are inline (span, strong, em, a, etc.)
    const blockChildren = Array.from(node.children).filter(child => {
      const cs = window.getComputedStyle(child);
      return cs.display !== 'inline' && cs.display !== 'inline-block';
    });
    return blockChildren.length === 0;
  }

  // ---- Extract rich text parts for a text element ----
  function extractTextParts(node) {
    const parts = [];
    
    function walk(n, parentStyle) {
      if (n.nodeType === 3) { // TEXT_NODE
        const text = n.textContent.replace(/\s+/g, ' ').trim();
        if (text) {
          parts.push({
            text: text,
            options: { ...parentStyle }
          });
        }
        return;
      }
      if (n.nodeType !== 1) return;
      
      const tag = n.tagName.toLowerCase();
      if (tag === 'script' || tag === 'style' || tag === 'svg') return;
      
      const style = window.getComputedStyle(n);
      if (style.display === 'none' || style.visibility === 'hidden') return;
      
      const textStyle = { ...parentStyle };
      
      // Override with element-specific styles
      if (style.fontWeight !== parentStyle.fontWeight) {
        const w = parseInt(style.fontWeight);
        textStyle.bold = (w >= 700 || style.fontWeight === 'bold');
      }
      if (style.fontStyle === 'italic') textStyle.italic = true;
      if (style.textDecorationLine && style.textDecorationLine.includes('underline')) textStyle.underline = true;
      
      const color = parseRgb(style.color);
      if (color) textStyle.color = color.hex;
      
      const fs = parseFloat(style.fontSize);
      if (fs && fs !== parentStyle.fontSize) textStyle.fontSize = Math.round(fs * 0.75);
      
      for (const child of n.childNodes) {
        walk(child, textStyle);
      }
    }
    
    const rootStyle = window.getComputedStyle(node);
    const rootColor = parseRgb(rootStyle.color);
    const baseOpts = {
      fontSize: Math.round(parseFloat(rootStyle.fontSize) * 0.75) || 14,
      color: rootColor ? rootColor.hex : '000000',
      bold: parseInt(rootStyle.fontWeight) >= 700 || rootStyle.fontWeight === 'bold',
    };
    
    for (const child of node.childNodes) {
      walk(child, baseOpts);
    }
    
    return parts;
  }

  // ---- Main DOM traversal ----
  function traverse(node, depth) {
    if (node.nodeType !== 1) return; // ELEMENT_NODE only
    
    const tag = node.tagName.toLowerCase();
    if (tag === 'script' || tag === 'style' || tag === 'svg' || tag === 'link' || tag === 'meta') return;
    
    const style = window.getComputedStyle(node);
    
    // Skip hidden elements
    if (style.display === 'none' || style.visibility === 'hidden') return;
    const opacity = parseFloat(style.opacity);
    if (isNaN(opacity) || opacity <= 0.01) return;
    
    const rect = node.getBoundingClientRect();
    
    // Skip invisible elements
    if (rect.width < 1 || rect.height < 1) return;
    
    // Skip elements completely outside root
    if (rect.right < rootRect.left - 10 || rect.left > rootRect.right + 10) return;
    if (rect.bottom < rootRect.top - 10 || rect.top > rootRect.bottom + 10) return;
    
    const order = domOrder++;
    
    // Calculate position relative to root (in inches)
    const x = (rect.left - rootRect.left) * PX_TO_INCH;
    const y = (rect.top - rootRect.top) * PX_TO_INCH;
    const w = rect.width * PX_TO_INCH;
    const h = rect.height * PX_TO_INCH;
    
    // Skip tiny decorative elements (< 10px)
    if (rect.width < 10 && rect.height < 10) {
      // Still recurse into children
      for (const child of node.children) {
        traverse(child, depth + 1);
      }
      return;
    }
    
    // Parse z-index
    let zIndex = depth; // default to depth for natural ordering
    if (style.zIndex !== 'auto') {
      const z = parseInt(style.zIndex);
      if (!isNaN(z)) zIndex = z;
    }
    
    // Parse background color
    const bgColor = parseRgb(style.backgroundColor);
    
    // Parse text color
    const textColor = parseRgb(style.color);
    
    // Parse box shadow
    const shadow = parseBoxShadow(style.boxShadow);
    
    // Parse border
    const border = parseBorder(style);
    
    // Parse border radius
    const borderRadius = parseFloat(style.borderTopLeftRadius) || 0;
    
    // Check for image
    let imageData = null;
    if (tag === 'img') {
      const src = node.src || node.getAttribute('src') || '';
      if (src) {
        try {
          // Try to get image as base64 via canvas
          const canvas = document.createElement('canvas');
          canvas.width = node.naturalWidth || rect.width;
          canvas.height = node.naturalHeight || rect.height;
          const ctx = canvas.getContext('2d');
          ctx.drawImage(node, 0, 0, canvas.width, canvas.height);
          const dataUrl = canvas.toDataURL('image/png');
          imageData = { src, base64: dataUrl };
        } catch (e) {
          // CORS issue - just store the src
          imageData = { src, base64: null };
        }
      }
    }
    
    // Check for background image
    let bgImageData = null;
    const bgImage = style.backgroundImage;
    if (bgImage && bgImage !== 'none' && bgImage.includes('url(')) {
      const urlMatch = bgImage.match(/url\(["']?([^"')]+)["']?\)/);
      if (urlMatch) {
        bgImageData = { src: urlMatch[1] };
      }
    }
    
    // Check for text content
    const hasText = isTextLeaf(node, style);
    const fullText = hasText ? getFullText(node) : '';
    
    // ---- Determine element type and add to results ----
    
    if (tag === 'img' && imageData) {
      // Image element
      results.push({
        type: 'image',
        x: Math.round(x * 100) / 100,
        y: Math.round(y * 100) / 100,
        w: Math.round(w * 100) / 100,
        h: Math.round(h * 100) / 100,
        zIndex,
        order,
        depth,
        imageData,
        borderRadius,
        opacity,
      });
    } else if (hasText && fullText.length > 0) {
      // Text element
      const fontSize = Math.round(parseFloat(style.fontSize) * 0.75) || 14;
      const fontFamily = style.fontFamily || 'sans-serif';
      // text-align: 浏览器 computedStyle 可能返回 'start' 而非 'left'
      const rawAlign = style.textAlign || 'start';
      const textAlign = rawAlign === 'start' ? 'left' : rawAlign === 'end' ? 'right' : rawAlign;
      const lineHeightPx = parseFloat(style.lineHeight) || parseFloat(style.fontSize) * 1.33;
      // Convert lineHeight to pt (same unit as fontSize) for PPTX
      const lineHeight = Math.round(lineHeightPx * 0.75 * 100) / 100;
      const letterSpacing = parseFloat(style.letterSpacing) || 0;
      
      // Extract rich text parts
      const textParts = extractTextParts(node);
      
      results.push({
        type: 'text',
        x: Math.round(x * 100) / 100,
        y: Math.round(y * 100) / 100,
        w: Math.round(w * 100) / 100,
        h: Math.round(h * 100) / 100,
        zIndex,
        order,
        depth,
        text: fullText.substring(0, 2000),
        textParts: textParts.length > 1 ? textParts : null,
        fontSize,
        fontFamily,
        color: textColor ? textColor.hex : '000000',
        bold: parseInt(style.fontWeight) >= 700 || style.fontWeight === 'bold',
        italic: style.fontStyle === 'italic',
        align: textAlign,
        lineHeight: Math.round(lineHeight * 100) / 100,
        letterSpacing,
        bgColor: bgColor ? { hex: bgColor.hex, alpha: bgColor.alpha } : null,
        shadow,
        border,
        borderRadius,
        opacity,
      });
    } else if (bgColor && bgColor.alpha > 0.05) {
      // Shape element (colored div without text)
      // Only add if it has meaningful visual presence
      if (rect.width >= 20 && rect.height >= 20) {
        results.push({
          type: 'shape',
          x: Math.round(x * 100) / 100,
          y: Math.round(y * 100) / 100,
          w: Math.round(w * 100) / 100,
          h: Math.round(h * 100) / 100,
          zIndex,
          order,
          depth,
          bgColor: { hex: bgColor.hex, alpha: bgColor.alpha },
          shadow,
          border,
          borderRadius,
          opacity,
        });
      }
    } else if (bgImageData) {
      // Background image element
      results.push({
        type: 'bgimage',
        x: Math.round(x * 100) / 100,
        y: Math.round(y * 100) / 100,
        w: Math.round(w * 100) / 100,
        h: Math.round(h * 100) / 100,
        zIndex,
        order,
        depth,
        bgImageData,
        borderRadius,
        opacity,
      });
    }
    
    // Recurse into children (skip if this is an img tag)
    if (tag !== 'img') {
      for (const child of node.children) {
        traverse(child, depth + 1);
      }
    }
  }

  // ---- Extract root background ----
  let rootBgColor = '#FFFFFF';
  const rootStyle = window.getComputedStyle(rootEl);
  const rootBg = parseRgb(rootStyle.backgroundColor);
  if (rootBg) rootBgColor = '#' + rootBg.hex;

  // ---- Execute traversal ----
  traverse(rootEl, 0);

  // ---- Sort by zIndex then DOM order ----
  results.sort((a, b) => {
    if (a.zIndex !== b.zIndex) return a.zIndex - b.zIndex;
    return a.order - b.order;
  });

  return {
    elements: results,
    bgColor: rootBgColor,
    rootWidth: rootRect.width,
    rootHeight: rootRect.height,
    elementCount: results.length,
  };
}
