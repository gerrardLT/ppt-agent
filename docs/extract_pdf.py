import fitz
import os

pdf_path = r'd:\5个项目\PPT_AGENT\docs\应该是目前最强的PPT Agent，附上完整思路分享.pdf'
output_dir = r'd:\5个项目\PPT_AGENT\docs\pdf_images'
text_output = r'd:\5个项目\PPT_AGENT\docs\pdf_full_text.txt'

os.makedirs(output_dir, exist_ok=True)

doc = fitz.open(pdf_path)

# Extract all text
full_text = []
for i, page in enumerate(doc):
    text = page.get_text()
    full_text.append(f"\n{'='*60}\n第 {i+1} 页\n{'='*60}\n{text}")

with open(text_output, 'w', encoding='utf-8') as f:
    f.write('\n'.join(full_text))

print(f"文字内容已保存到: {text_output}")
print(f"总页数: {len(doc)}")

# Extract all images
img_count = 0
for i, page in enumerate(doc):
    images = page.get_images(full=True)
    for j, img in enumerate(images):
        xref = img[0]
        pix = fitz.Pixmap(doc, xref)
        if pix.n < 5:  # GRAY or RGB
            img_path = os.path.join(output_dir, f"page{i+1}_img{j+1}.png")
            pix.save(img_path)
        else:  # CMYK
            pix2 = fitz.Pixmap(fitz.csRGB, pix)
            img_path = os.path.join(output_dir, f"page{i+1}_img{j+1}.png")
            pix2.save(img_path)
        img_count += 1
        print(f"提取图片: page{i+1}_img{j+1}.png ({pix.width}x{pix.height})")

print(f"\n共提取 {img_count} 张图片，保存到: {output_dir}")
doc.close()
