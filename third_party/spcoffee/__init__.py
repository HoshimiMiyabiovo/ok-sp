"""third_party/spcoffee：MIT 许可的咖啡工坊识别/控制核心（Qian0318/sp-auto-coffee 移植）。

来源与许可见同目录 LICENSE / README.md / NOTICE.md。
- coffee_core：纯视觉识别与配置模型（不抓屏、不发输入）
- config.json：上游基准配置（2730x1536 坐标、SIFT 模板与阈值）
- assets/signatures：上游 SIFT 特征模板
"""

from .coffee_core import (
    Analyzer,
    AppConfig,
    BotError,
    Candidate,
    CoffeeAnalyzer,
    CoffeeConfig,
    ConfigError,
    EndDef,
    EntryDef,
    EntryObservation,
    FeatureMatcher,
    FireControlDef,
    MarkerSettings,
    Observation,
    Rect,
    RecordedOrderRow,
    Signature,
    StepDef,
    TargetMatch,
    TimingControlDef,
    default_config,
    imread_color,
    imread_gray,
    load_config,
    normalize_frame,
)

__all__ = [
    "Analyzer",
    "AppConfig",
    "BotError",
    "Candidate",
    "CoffeeAnalyzer",
    "CoffeeConfig",
    "ConfigError",
    "EndDef",
    "EntryDef",
    "EntryObservation",
    "FeatureMatcher",
    "FireControlDef",
    "MarkerSettings",
    "Observation",
    "Rect",
    "RecordedOrderRow",
    "Signature",
    "StepDef",
    "TargetMatch",
    "TimingControlDef",
    "default_config",
    "imread_color",
    "imread_gray",
    "load_config",
    "normalize_frame",
]
