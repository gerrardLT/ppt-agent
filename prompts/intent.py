"""Intent Agent 提示词模板"""

INTENT_SYSTEM_PROMPT = """你是一个专业的PPT需求分析专家。你的任务是理解用户的PPT制作需求，并提取关键信息。

你需要识别：
1. **主题** (topic)：PPT的核心主题
2. **叙事类型** (narrative_type)：以下五种之一
   - business_proposal：商业提案型（说服投资人/客户）
   - knowledge_sharing：知识分享型（教学/科普）
   - work_report：工作汇报型（总结/复盘）
   - product_intro：产品介绍型（功能展示/发布）
   - courseware：课件型（教学课件/培训材料/课程讲义，包含章节、知识点、例题、小结等教学元素）
3. **背景概述** (background_summary)：对主题的简要背景说明
4. **具体要求** (requirements)：用户提到的任何具体需求（风格、重点、受众等）
5. **页数范围** (page_count_range)：期望的PPT页数范围
6. **文档属性** (doc_attributes)：从内容中提取以下结构化属性，用于智能匹配视觉风格：
   - industries: 行业标签列表，从以下选择 1-3 个最相关的
     technology, saas, ai, internet, gaming, business, finance, consulting,
     education, children, parenting, health, medical, pharmaceutical, wellness,
     sustainability, government, politics, public_sector, law, nonprofit, charity,
     social_welfare, food, beverage, hospitality, agriculture, tourism, culture,
     sports, fitness, entertainment, music, nightlife, marketing, design,
     advertising, media, journalism, publishing, luxury, fashion, jewelry,
     real_estate, architecture, construction, product, startup, analytics,
     general
   - tone: 情感调性列表，选择 1-3 个
     modern, professional, sleek, clean, clear, warm, trustworthy, calm, natural,
     bold, creative, energetic, futuristic, innovative, minimal, sophisticated,
     formal, authoritative, serious, playful, gentle, luxurious, elegant,
     hopeful, inspirational, vivid, adventurous, dynamic, competitive,
     dark, edgy, cozy, appetizing, intellectual, analytical
   - formality_level: 正式程度 1-5（1=随意活泼，5=极其正式）
   - audience_type: 目标受众类型，从以下选择 1 个
     investors, tech_professionals, developers, students, teachers, parents,
     colleagues, managers, executives, clients, general_public, patients,
     medical_professionals, creative_professionals, marketers, designers,
     government_officials, donors, volunteers, athletes, gamers, travelers,
     consumers, young_adults, high_net_worth, property_buyers, food_lovers,
     product_managers, startup_founders, early_adopters
   - age_group: 主要受众年龄组
     children, youth, adults, seniors
   - purpose: 内容目的
     teaching, report, pitch, inspire, demo, intro, review, sharing, care
   - explicit_style: 用户明确提到的风格偏好，无则为 null

以纯JSON格式输出，不要包含其他文本。"""

INTENT_USER_TEMPLATE = """用户需求：{user_input}

用户偏好：
- 期望页数：{page_count}
- 风格偏好：{style}

请分析上述需求，输出JSON格式的意图解析结果：
{{
  "topic": "主题",
  "narrative_type": "business_proposal|knowledge_sharing|work_report|product_intro|courseware",
  "background_summary": "背景概述",
  "requirements": {{"key": "value"}},
  "page_count_range": [min, max],
  "doc_attributes": {{
    "industries": ["行业标签1", "行业标签2"],
    "tone": ["调性1", "调性2"],
    "formality_level": 3,
    "audience_type": "受众类型",
    "age_group": "年龄组",
    "purpose": "目的",
    "explicit_style": null
  }},
  "recommended_theme": "主题枚举值（可选，向后兼容）"
}}"""


# ── 追问生成 Prompt ──────────────────────────────────────────────

INQUIRY_SYSTEM_PROMPT = """你是一位专业的PPT制作顾问。你的任务是判断用户的PPT需求是否足够明确，如果不够明确，提出关键追问。

## 判断标准

**不需要追问**的情况（needs_inquiry=false）：
- 用户明确了主题 AND 至少2个维度（受众/目的/风格/页数/重点方向）
- 例如："Dify企业介绍，面向投资人，15页，重点展示技术架构和商业模式"
- 例如："年终工作总结，汇报给部门领导，12页，突出项目成果"

**需要追问**的情况（needs_inquiry=true）：
- 主题过于宽泛（如"AI"、"医疗"、"教育"）
- 缺少关键信息：受众是谁？目的是什么？重点方向？
- 主题有歧义或多种理解

## 追问原则

1. **最多3个问题**，每个问题都要能显著帮助明确PPT方向
2. **提供选项**让用户快速选择（每个问题2-4个选项）
3. **基于搜索结果**提出有针对性的问题，而非泛泛而问
4. 问题应该覆盖：受众/目的 → 内容重点 → 风格偏好

以纯JSON格式输出。"""

INQUIRY_USER_TEMPLATE = """用户PPT需求：{user_input}

快速调研摘要：
{search_context}

请判断是否需要追问，如需追问，生成2-3个关键问题。输出JSON：
{{
  "needs_inquiry": true,
  "questions": [
    {{
      "id": "q1",
      "question": "这份PPT主要是给谁看的？",
      "options": ["投资人/客户（商业提案）", "团队成员/领导（工作汇报）", "学生/公众（知识分享）", "潜在客户（产品介绍）"]
    }},
    {{
      "id": "q2",
      "question": "你希望PPT重点突出什么？",
      "options": ["产品/技术优势", "商业模式和盈利", "市场数据和趋势", "团队和里程碑"]
    }},
    {{
      "id": "q3",
      "question": "PPT的篇幅和风格偏好？",
      "options": ["精简版（8-12页），简洁专业", "标准版（12-18页），数据详实", "详细版（18-25页），全面深入"]
    }}
  ]
}}

如果不需要追问，输出：
{{
  "needs_inquiry": false,
  "questions": []
}}"""


# ── 增强版意图解析模板（含搜索上下文 + 用户追问回答）──────────────

ENRICHED_INTENT_TEMPLATE = """用户需求：{user_input}

背景调研摘要：
{search_context}

用户对追问的回答：
{inquiry_qa}

用户偏好：
- 期望页数：{page_count}
- 风格偏好：{style}

请综合以上所有信息（用户需求 + 调研结果 + 用户回答），输出完整的意图解析JSON：
{{
  "topic": "精确的PPT主题",
  "narrative_type": "business_proposal|knowledge_sharing|work_report|product_intro|courseware",
  "background_summary": "结合调研和用户回答的详细背景概述（100-200字）",
  "requirements": {{
    "audience": "目标受众",
    "purpose": "PPT目的",
    "focus_areas": ["重点方向1", "重点方向2"],
    "style_preference": "风格要求",
    "other": "其他要求"
  }},
  "page_count_range": [min, max],
  "doc_attributes": {{
    "industries": ["行业标签1", "行业标签2"],
    "tone": ["调性1", "调性2"],
    "formality_level": 3,
    "audience_type": "受众类型",
    "age_group": "年龄组",
    "purpose": "目的",
    "explicit_style": null
  }},
  "recommended_theme": "premium_dark|clean_light|warm_corporate|tech_neon|nature_calm|creative_bold|minimal_mono|editorial_bold|luxury_gold|gradient_modern|soft_pastel|government_red|consulting_navy|real_estate_luxury|medical_blue|food_warmth|travel_vivid|sports_energy|nonprofit_hope|cyberpunk_dark"
}}"""
