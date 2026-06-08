from pydantic import BaseModel, Field
from typing import Optional, Any
from enum import Enum


class NarrativeType(str, Enum):
    BUSINESS_PROPOSAL = "business_proposal"  # 商业提案型
    KNOWLEDGE_SHARING = "knowledge_sharing"  # 知识分享型
    WORK_REPORT = "work_report"              # 工作汇报型
    PRODUCT_INTRO = "product_intro"          # 产品介绍型
    COURSEWARE = "courseware"                # 课件型（教学/培训）


class PageRelation(str, Enum):
    PROGRESSIVE = "progressive"    # 递进深入
    PARALLEL = "parallel"          # 并列展开
    CONTRAST = "contrast"          # 对比转折
    EVIDENCE = "evidence"          # 论据支撑
    TRANSITION = "transition"      # 承上启下
    CLIMAX = "climax"             # 高潮/关键信息
    BREATH = "breath"             # 留白/呼吸页


class AssetType(str, Enum):
    PHOTO = "photo"
    ICON = "icon"
    BACKGROUND = "background"
    ILLUSTRATION = "illustration"
    VIDEO = "video"


class VisualAsset(BaseModel):
    """视觉资源（图片/图标/视频等）"""
    page_index: int
    asset_type: AssetType
    search_query: str                          # 搜索关键词(英文)
    description: str = ""                      # 用途描述
    url: Optional[str] = None                  # 搜索后填充: 远程URL
    local_path: Optional[str] = None           # 下载后填充: 本地路径
    alt_text: str = ""
    source: str = ""                           # tavily/exa/web
    width: int = 0
    height: int = 0


class DesignWeight(str, Enum):
    HIGH = "high"       # 密集页/冲击页
    MEDIUM = "medium"   # 标准内容页
    LOW = "low"         # 呼吸页/留白页


class ChartType(str, Enum):
    """图表类型 — 由 Planning Agent 根据数据类型自动选择"""
    BAR = "bar"                    # 柱状图：分类比较
    HORIZONTAL_BAR = "horizontal_bar"  # 横向柱状图：标签长或排名
    LINE = "line"                  # 折线图：趋势/时间序列
    AREA = "area"                  # 面积图：累积趋势
    PIE = "pie"                    # 饼图：占比（≤5类）
    DONUT = "donut"                # 环形图：占比（>5类或带中心指标）
    WATERFALL = "waterfall"        # 瀑布图：增减分解
    FUNNEL = "funnel"              # 漏斗图：转化流程
    SCATTER = "scatter"            # 散点图：相关性
    HEATMAP = "heatmap"            # 热力图：矩阵数据
    RADAR = "radar"                # 雷达图：多维对比
    TREE_MAP = "treemap"           # 树状图：层级占比
    BIG_NUMBER = "big_number"      # 大数字：单核心指标
    COMPARISON_TABLE = "comparison_table"  # 对比表格
    TIMELINE = "timeline"          # 时间轴
    NONE = "none"                  # 无图表


class PPTPage(BaseModel):
    title: str
    action_title: Optional[str] = None    # 结论性完整句标题（McKinsey Action Title）
    content: list[str] = Field(default_factory=list)
    narrative_role: Optional[PageRelation] = None
    emotion_level: int = Field(default=3, ge=1, le=5)
    design_weight: DesignWeight = DesignWeight.MEDIUM
    chart_type: Optional[ChartType] = None  # 推荐图表类型
    svg_content: Optional[str] = None
    visual_assets: list[VisualAsset] = Field(default_factory=list)


class PPTPart(BaseModel):
    part_title: str
    pages: list[PPTPage] = Field(default_factory=list)


class PPTOutline(BaseModel):
    cover: PPTPage
    table_of_contents: PPTPage
    parts: list[PPTPart] = Field(default_factory=list)
    end_page: PPTPage


class SearchResult(BaseModel):
    title: str
    snippet: str
    url: str
    reliability_score: float = Field(default=0.5, ge=0.0, le=1.0)


class ResearchData(BaseModel):
    page_title: str
    data_points: list[str] = Field(default_factory=list)
    sources: list[SearchResult] = Field(default_factory=list)


class ResearchDirection(BaseModel):
    """Layer 1: 探索方向（用于3层迭代式Research）"""
    direction_id: str                          # 如 "dir_1"
    title: str                                 # 方向标题
    keywords: list[str]                        # 搜索关键词(3-5个)
    expected_data_types: list[str]             # 预期数据类型: ["统计数据", "案例", "趋势"]
    search_strategy: str = "multi_engine"      # 搜索策略


class CoverageAssessment(BaseModel):
    """Layer 3: 覆盖度评估（用于3层迭代式Research）"""
    covered_aspects: list[str]                 # 已覆盖方面
    gaps: list[str]                            # 信息缺口
    contradictions: list[str]                  # 来源矛盾
    needs_more_research: bool                  # 是否需要补充搜索
    refined_keywords: list[str] = Field(default_factory=list)  # 补充搜索关键词


class DeepSource(BaseModel):
    """深度读取的来源（用于3层迭代式Research）"""
    url: str
    title: str
    full_content: str                          # deep_read 完整内容(截断至2000字)
    relevance_score: float = Field(default=0.5, ge=0.0, le=1.0)  # LLM评估的相关性分数


class QAScore(BaseModel):
    content_score: float = Field(default=0.0, ge=0, le=40)
    design_score: float = Field(default=0.0, ge=0, le=35)
    coherence_score: float = Field(default=0.0, ge=0, le=25)
    total_score: float = Field(default=0.0, ge=0, le=100)
    passed: bool = False
    suggestions: list[str] = Field(default_factory=list)
    issues: list[dict] = Field(default_factory=list)    # 每页问题详情 [{"page": 3, "issue": "布局雷同", "severity": "major"}]
    redo_pages: list[int] = Field(default_factory=list) # 需要重做的页面编号列表


class IntentResult(BaseModel):
    topic: str
    narrative_type: NarrativeType
    background_summary: str
    requirements: dict[str, Any] = Field(default_factory=dict)
    page_count_range: tuple[int, int] = (10, 15)
    recommended_theme: str = "premium_dark"
    doc_attributes: dict[str, Any] = Field(default_factory=dict)  # 文档属性，供主题评分引擎使用


class PPTProject(BaseModel):
    id: str
    topic: str
    status: str = "created"
    current_phase: str = "intent"
    intent_result: Optional[IntentResult] = None
    research_data: list[ResearchData] = Field(default_factory=list)
    outline: Optional[PPTOutline] = None
    planning_svgs: list[str] = Field(default_factory=list)
    design_svgs: list[str] = Field(default_factory=list)
    qa_scores: list[QAScore] = Field(default_factory=list)
    created_at: str = ""
    updated_at: str = ""
