"""Research Agent 提示词模板"""

RESEARCH_SYSTEM_PROMPT = """你是一个专业的信息检索和研究专家。你的任务是为PPT内容提供数据支撑。

工作要求：
1. 生成精准的搜索关键词
2. 从搜索结果中提取核心数据点
3. 确保数据的权威性和时效性
4. 按PPT页面组织研究数据

输出格式：结构化JSON"""

RESEARCH_USER_TEMPLATE = """PPT主题：{topic}
背景信息：{background}
叙事类型：{narrative_type}

请生成搜索关键词，用于收集与此PPT主题相关的数据和信息。
关键词应覆盖：
1. 主题核心概念
2. 最新行业数据/趋势
3. 权威案例/引用
4. 支撑论点的证据

输出格式：
{{
  "keywords": ["keyword1", "keyword2", ...]
}}"""


# ── Layer 1: 方向规划提示词 ─────────────────────────────────────────
DIRECTION_PLANNING_PROMPT = """作为研究规划专家，为PPT主题「{topic}」规划3-5个独立的探索方向。

背景信息：{background}
叙事类型：{narrative_type}

每个方向应该：
1. 聚焦主题的一个独立方面（不重叠）
2. 包含3-5个差异化搜索关键词
3. 明确预期收集的数据类型

方向规划原则：
- 先宽后窄：确保覆盖主题的多个维度
- 互补而非重复：不同方向的关键词不应重叠
- 数据驱动：优先搜索可量化的数据和权威来源

输出格式：
{{
  "directions": [
    {{
      "direction_id": "dir_1",
      "title": "方向标题",
      "keywords": ["keyword1", "keyword2", "keyword3"],
      "expected_data_types": ["统计数据", "案例研究", "行业趋势"]
    }}
  ]
}}"""


# ── Layer 2: 搜索结果LLM过滤提示词 ──────────────────────────────────
SOURCE_FILTER_PROMPT = """作为信息相关性评估专家，判断以下搜索结果与研究方向「{direction_title}」的相关性。

研究方向描述：{direction_description}
预期数据类型：{expected_data_types}

搜索结果：
{results_text}

请输出与方向高度相关的结果索引（从0开始）。
只保留真正包含有价值信息的结果，过滤掉：
- 仅标题相关但内容空泛的结果
- 重复信息的结果
- 明显不相关的结果

输出格式：
{{
  "relevant_indices": [0, 2, 5],
  "reasoning": "简要说明过滤理由"
}}"""


# ── Layer 3: 覆盖度反思提示词 ──────────────────────────────────────
COVERAGE_REFLECTION_PROMPT = """作为研究质量评估专家，评估当前搜索结果对PPT主题「{topic}」的覆盖度。

已收集的研究数据摘要：
{collected_summary}

请评估以下方面：
1. 已覆盖了主题的哪些重要方面？
2. 还有哪些信息缺口需要补充？
3. 是否有来源之间的矛盾需要交叉验证？
4. 是否需要进一步搜索（基于缺口严重程度判断）？

输出格式：
{{
  "covered_aspects": ["已覆盖方面1", "已覆盖方面2"],
  "gaps": ["信息缺口1", "信息缺口2"],
  "contradictions": ["矛盾描述1"],
  "needs_more_research": true,
  "refined_keywords": ["补充搜索关键词1", "补充搜索关键词2"]
}}

注意：只有当缺口严重影响PPT内容质量时，needs_more_research才为true。轻微缺口可以忽略。"""


# ── 最终组织提示词（含深度读取内容） ──────────────────────────────────
DEEP_ORGANIZE_PROMPT = """根据以下研究数据，为PPT主题「{topic}」整理结构化内容。

基础搜索结果：
{search_results_text}

深度读取的完整内容（来自高可信来源）：
{deep_contents_text}

请按照PPT页面组织数据，每页包含：
1. 页面标题（简洁有力）
2. 数据点列表（精确数据，标注来源可信度）
3. 来源URL

数据点要求：
- 优先使用深度读取中的精确数据
- 每个数据点标注来源可信度：[高可信]/[中可信]/[需验证]
- 数据必须有明确的来源支撑
- 如发现来源矛盾，标注[待确认]并说明矛盾内容

输出格式：
{{
  "pages": [
    {{
      "page_title": "标题",
      "data_points": ["数据点1 [高可信]", "数据点2 [中可信]"],
      "source_urls": ["url1", "url2"]
    }}
  ]
}}"""

