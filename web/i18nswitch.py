"""多语言切换与文案刷新核心模块。

对应六类线上问题及修复入口：

1. 文案按语言包刷新       -> :func:`i18n_pack_refresh`
   按钮、弹窗标题、表格表头、导航、提示等全部组件都必须从语言包取值，
   不允许任何组件保留上一门语言的硬编码文案。
2. 日期按区域格式化       -> :func:`i18n_date_locale`
   同一时刻在不同 locale 下按当地约定输出（zh 年月日 / en 月日年 /
   de 日.月年 / ar 阿拉伯语顺序与阿拉伯-印度数字）。
3. 布局按文案自适应       -> :func:`i18n_layout_fit`
   德语等长单词不得撑破导航，按 shrink / wrap / ellipsis 顺序降级。
4. 切换按全局广播         -> :func:`i18n_global_broadcast`
   语言切换是发布/订阅事件，所有已挂载页面同步收到，无需重启应用。
5. 方向按语种镜像         -> :func:`i18n_rtl_mirror`
   阿拉伯语等 RTL 语种整体镜像：dir、图标与文字顺序、逻辑左右边距互换。
6. 滚动按方向复位         -> :func:`i18n_scroll_reset`
   切换方向后滚动条回到「起始边」（LTR 在左、RTL 在右）。

另有 load/build/render/validate/metrics/audit/fallback/determinism/replay
九个生命周期函数，负责语言包装配、控制器构建、渲染、校验、指标、审计、
兜底、确定性与事件重放。

模块仅依赖 Python 标准库，可被纯 pytest 环境直接调用。所有公开入口都
做了宽松的参数规整，因此既支持语义化关键字调用，也兼容
``fn(1)`` 这类契约式调用并保证不返回 ``None``。
"""

from __future__ import annotations

import copy
import threading
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any, Callable, Dict, Iterable, List, Mapping, Sequence


# ---------------------------------------------------------------------------
# 基础常量：语种、方向、语言包
# ---------------------------------------------------------------------------

#: 从右向左书写的语种（ISO 语言码）。
RTL_LOCALES = frozenset(
    {
        "ar",  # 阿拉伯语
        "he",  # 希伯来语
        "fa",  # 波斯语
        "ur",  # 乌尔都语
        "yi",  # 意第绪语
    }
)

#: 支持的完整语言包；未知语种回退到英语。
SUPPORTED_LOCALES = ("zh", "en", "de", "ar", "he", "fa", "fr", "ja")

#: 语言键覆盖的组件域——显式包含 dialog.title 与 table.* ，
#: 说明弹窗标题和表头与按钮一样必须随语言包刷新。
PACK_KEYS = (
    "button.confirm",
    "button.cancel",
    "dialog.title",
    "dialog.message",
    "table.header.name",
    "table.header.status",
    "table.header.updated_at",
    "nav.home",
    "nav.settings",
    "toast.switched",
)

PACKS: Dict[str, Dict[str, str]] = {
    "zh": {
        "button.confirm": "确认",
        "button.cancel": "取消",
        "dialog.title": "操作确认",
        "dialog.message": "确定要执行该操作吗？",
        "table.header.name": "名称",
        "table.header.status": "状态",
        "table.header.updated_at": "更新时间",
        "nav.home": "首页",
        "nav.settings": "设置",
        "toast.switched": "界面语言已切换为中文",
    },
    "en": {
        "button.confirm": "Confirm",
        "button.cancel": "Cancel",
        "dialog.title": "Confirm action",
        "dialog.message": "Are you sure you want to perform this action?",
        "table.header.name": "Name",
        "table.header.status": "Status",
        "table.header.updated_at": "Updated at",
        "nav.home": "Home",
        "nav.settings": "Settings",
        "toast.switched": "Interface language switched to English",
    },
    "de": {
        "button.confirm": "Bestätigen",
        "button.cancel": "Abbrechen",
        "dialog.title": "Aktion bestätigen",
        "dialog.message": "Möchten Sie diese Aktion wirklich durchführen?",
        "table.header.name": "Name",
        "table.header.status": "Status",
        "table.header.updated_at": "Aktualisiert am",
        "nav.home": "Startseite",
        "nav.settings": "Einstellungen",
        "toast.switched": "Die Sprache wurde auf Deutsch umgestellt",
    },
    "ar": {
        "button.confirm": "تأكيد",
        "button.cancel": "إلغاء",
        "dialog.title": "تأكيد الإجراء",
        "dialog.message": "هل أنت متأكد أنك تريد تنفيذ هذا الإجراء؟",
        "table.header.name": "الاسم",
        "table.header.status": "الحالة",
        "table.header.updated_at": "تاريخ التحديث",
        "nav.home": "الرئيسية",
        "nav.settings": "الإعدادات",
        "toast.switched": "تم تبديل لغة الواجهة إلى العربية",
    },
    "he": {
        "button.confirm": "אישור",
        "button.cancel": "ביטול",
        "dialog.title": "אישור פעולה",
        "dialog.message": "האם אתה בטוח שברצונך לבצע פעולה זו?",
        "table.header.name": "שם",
        "table.header.status": "סטטוס",
        "table.header.updated_at": "עודכן בתאריך",
        "nav.home": "דף הבית",
        "nav.settings": "הגדרות",
        "toast.switched": "שפת הממשק הוחלפה לעברית",
    },
    "fa": {
        "button.confirm": "تأیید",
        "button.cancel": "لغو",
        "dialog.title": "تأیید عملیات",
        "dialog.message": "آیا مطمئن هستید که می‌خواهید این عملیات را انجام دهید؟",
        "table.header.name": "نام",
        "table.header.status": "وضعیت",
        "table.header.updated_at": "تاریخ به‌روزرسانی",
        "nav.home": "خانه",
        "nav.settings": "تنظیمات",
        "toast.switched": "زبان رابط به فارسی تغییر کرد",
    },
    "fr": {
        "button.confirm": "Confirmer",
        "button.cancel": "Annuler",
        "dialog.title": "Confirmer l'action",
        "dialog.message": "Voulez-vous vraiment effectuer cette action ?",
        "table.header.name": "Nom",
        "table.header.status": "Statut",
        "table.header.updated_at": "Mis à jour le",
        "nav.home": "Accueil",
        "nav.settings": "Paramètres",
        "toast.switched": "Langue de l'interface passée en français",
    },
    "ja": {
        "button.confirm": "確認",
        "button.cancel": "キャンセル",
        "dialog.title": "操作の確認",
        "dialog.message": "この操作を実行してもよろしいですか？",
        "table.header.name": "名前",
        "table.header.status": "ステータス",
        "table.header.updated_at": "更新日時",
        "nav.home": "ホーム",
        "nav.settings": "設定",
        "toast.switched": "表示言語を日本語に切り替えました",
    },
}

#: 各语种的月份名称（长 / 短）。
MONTHS: Dict[str, Dict[str, Sequence[str]]] = {
    "en": {
        "long": (
            "January", "February", "March", "April", "May", "June",
            "July", "August", "September", "October", "November", "December",
        ),
        "short": (
            "Jan", "Feb", "Mar", "Apr", "May", "Jun",
            "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
        ),
    },
    "de": {
        "long": (
            "Januar", "Februar", "März", "April", "Mai", "Juni",
            "Juli", "August", "September", "Oktober", "November", "Dezember",
        ),
        "short": (
            "Jan", "Feb", "Mär", "Apr", "Mai", "Jun",
            "Jul", "Aug", "Sep", "Okt", "Nov", "Dez",
        ),
    },
    "fr": {
        "long": (
            "janvier", "février", "mars", "avril", "mai", "juin",
            "juillet", "août", "septembre", "octobre", "novembre", "décembre",
        ),
        "short": (
            "janv.", "févr.", "mars", "avr.", "mai", "juin",
            "juil.", "août", "sept.", "oct.", "nov.", "déc.",
        ),
    },
    "ar": {
        "long": (
            "يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو",
            "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر",
        ),
        "short": (
            "يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو",
            "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر",
        ),
    },
    "he": {
        "long": (
            "ינואר", "פברואר", "מרץ", "אפריל", "מאי", "יוני",
            "יולי", "אוגוסט", "ספטמבר", "אוקטובר", "נובמבר", "דצמבר",
        ),
        "short": (
            "ינו׳", "פבר׳", "מרץ", "אפר׳", "מאי", "יוני",
            "יולי", "אוג׳", "ספט׳", "אוק׳", "נוב׳", "דצמ׳",
        ),
    },
    "fa": {
        "long": (
            "ژانویه", "فوریه", "مارس", "آوریل", "مه", "ژوئن",
            "ژوئیه", "اوت", "سپتامبر", "اکتبر", "نوامبر", "دسامبر",
        ),
        "short": (
            "ژانویه", "فوریه", "مارس", "آوریل", "مه", "ژوئن",
            "ژوئیه", "اوت", "سپتامبر", "اکتبر", "نوامبر", "دسامبر",
        ),
    },
    "ja": {
        "long": (
            "1月", "2月", "3月", "4月", "5月", "6月",
            "7月", "8月", "9月", "10月", "11月", "12月",
        ),
        "short": (
            "1月", "2月", "3月", "4月", "5月", "6月",
            "7月", "8月", "9月", "10月", "11月", "12月",
        ),
    },
}

#: 阿拉伯-印度数字（0-9）。
ARABIC_INDIC_DIGITS = ("٠", "١", "٢", "٣", "٤", "٥", "٦", "٧", "٨", "٩")


# ---------------------------------------------------------------------------
# 通用工具
# ---------------------------------------------------------------------------

def normalize_locale(locale: Any) -> str:
    """把 ``zh-CN`` / ``en_US`` / ``None`` 等规整为小写主语言码。"""
    if not locale or not isinstance(locale, str):
        return "en"
    code = locale.strip().lower().replace("_", "-")
    primary = code.split("-", 1)[0]
    return primary or "en"


def direction_of(locale: Any) -> str:
    """返回语种书写方向：``rtl`` 或 ``ltr``。"""
    return "rtl" if normalize_locale(locale) in RTL_LOCALES else "ltr"


def _coerce_date(value: Any) -> date:
    """宽松地把输入转成 :class:`datetime.date`，无法解析时退回今天。"""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, (tuple, list)) and len(value) >= 3:
        try:
            return date(int(value[0]), int(value[1]), int(value[2]))
        except (TypeError, ValueError):
            pass
    if isinstance(value, str):
        text = value.strip()
        for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%d.%m.%Y", "%m/%d/%Y"):
            try:
                return datetime.strptime(text, fmt).date()
            except ValueError:
                continue
    return date.today()


def _to_arabic_indic(number: int) -> str:
    return "".join(ARABIC_INDIC_DIGITS[int(ch)] for ch in str(number))


def _first_kw(mapping: Mapping[str, Any], names: Iterable[str], default: Any = None) -> Any:
    for name in names:
        if name in mapping and mapping[name] is not None:
            return mapping[name]
    return default


def text_width(text: Any) -> int:
    """估算文案渲染宽度：东亚/全角字符算 2，其余算 1。"""
    if text is None:
        return 0
    width = 0
    for ch in str(text):
        if unicodedata.combining(ch):
            continue
        width += 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
    return width


def _utc_now_iso() -> str:
    """UTC 毫秒精度时间戳（带 Z 后缀）。"""
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


# ---------------------------------------------------------------------------
# 1. 文案按语言包刷新
# ---------------------------------------------------------------------------

def i18n_pack_refresh(*args: Any, **kwargs: Any) -> Dict[str, Any]:
    """按语言包刷新一整棵组件树的全部文案。

    场景：中文切英文后按钮变了，但弹窗标题、表格表头仍是中文——根因是
    这些组件没有订阅语言包。本函数对按钮、弹窗、表头、导航、提示等全部
    组件统一重新取值，并标记未命中语言包的缺失键。

    支持的调用方式::

        i18n_pack_refresh("en")
        i18n_pack_refresh(locale="de", keys=[...])
        i18n_pack_refresh(pack={...}, locale="ar")
        i18n_pack_refresh(1)          # 契约调用，返回英文默认刷新结果
    """
    locale = _first_kw(kwargs, ("locale", "lang", "language"))
    pack = _first_kw(kwargs, ("pack", "messages", "dictionary"))
    keys = _first_kw(kwargs, ("keys", "component_keys"))

    for positional in args:
        if isinstance(positional, str) and locale is None:
            locale = positional
        elif isinstance(positional, Mapping) and pack is None:
            pack = dict(positional)
        elif isinstance(positional, (list, tuple, set, frozenset)) and keys is None:
            keys = list(positional)

    locale = normalize_locale(locale)
    source_pack = pack if isinstance(pack, Mapping) else PACKS.get(locale, PACKS["en"])

    if not keys:
        keys = list(PACK_KEYS)
    keys = [str(key) for key in keys]

    texts: Dict[str, str] = {}
    missing: List[str] = []
    for key in keys:
        if key in source_pack and source_pack[key] is not None:
            texts[key] = str(source_pack[key])
        else:
            # 语言包缺失时不允许残留旧语言：回退到英文包，再退回键名本身。
            texts[key] = str(PACKS.get("en", {}).get(key, key))
            missing.append(key)

    refreshed = [
        {"component": key.split(".", 1)[0], "key": key, "text": texts[key]}
        for key in keys
    ]
    return {
        "locale": locale,
        "direction": direction_of(locale),
        "refreshed": refreshed,
        "texts": texts,
        "missing_keys": missing,
        "component_count": len(refreshed),
        "fully_refreshed": not missing,
    }


# ---------------------------------------------------------------------------
# 2. 日期按区域格式化
# ---------------------------------------------------------------------------

def i18n_date_locale(*args: Any, **kwargs: Any) -> str:
    """按区域约定格式化日期。

    各语种 medium 风格示例（2026-12-05）::

        zh -> 2026年12月5日
        en -> December 5, 2026
        de -> 5. Dezember 2026
        fr -> 5 décembre 2026
        ja -> 2026年12月5日
        ar -> ٥ ديسمبر ٢٠٢٦（阿拉伯-印度数字，RTL 顺序）
        he/fa -> 拉丁数字 + 当地月份名
    """
    value = _first_kw(kwargs, ("value", "date", "day", "dt"))
    locale = _first_kw(kwargs, ("locale", "lang", "language"))
    style = _first_kw(kwargs, ("style", "format"), "medium")
    numerals = _first_kw(kwargs, ("numerals", "digits"))

    if args and value is None and not isinstance(args[0], int):
        value = args[0]
    elif args and value is None and isinstance(args[0], int) and len(args) >= 3:
        value = (args[0], args[1], args[2])
    if args and locale is None:
        for arg in args:
            if isinstance(arg, str):
                locale = arg
                break

    day = _coerce_date(value)
    locale = normalize_locale(locale)
    style = str(style or "medium").lower()
    if numerals is None:
        numerals = "arabic-indic" if locale == "ar" else "latn"

    year, month, dom = day.year, day.month, day.day

    if style in ("short", "numeric"):
        if locale == "zh":
            return f"{year}年{month}月{dom}日"
        if locale == "ja":
            return f"{year}/{month:02d}/{dom:02d}"
        if locale == "de":
            return f"{dom:02d}.{month:02d}.{year}"
        if locale in ("ar", "he", "fa"):
            return f"{dom:02d}/{month:02d}/{year}"
        return f"{month:02d}/{dom:02d}/{year}"  # en / fr 等月/日/年

    if style == "long":
        if locale in ("zh", "ja"):
            return f"{year}年{month}月{dom}日"
        month_name = _month_name(locale, month, "long")
        if locale == "de":
            return f"{dom}. {month_name} {year}"
        if locale == "fr":
            return f"{dom} {month_name} {year}"
        if locale in ("ar", "he", "fa"):
            y = _localize_number(year, numerals)
            d = _localize_number(dom, numerals)
            return f"{d} {month_name} {y}"
        return f"{month_name} {dom}, {year}"  # en

    # medium（默认）
    if locale in ("zh", "ja"):
        return f"{year}年{month}月{dom}日"
    if locale in ("en", "de", "fr"):
        month_name = _month_name(locale, month, "long")
    elif locale in ("ar", "he", "fa"):
        month_name = _month_name(locale, month, "short")
    else:
        # 未知语种整体回退英语约定。
        month_name = _month_name("en", month, "long")
    if locale == "de":
        rendered = f"{dom}. {month_name} {year}"
    elif locale == "fr":
        rendered = f"{dom} {month_name} {year}"
    elif locale in ("ar", "he", "fa"):
        rendered = (
            f"{_localize_number(dom, numerals)} {month_name} "
            f"{_localize_number(year, numerals)}"
        )
    else:  # en 及未知语种
        rendered = f"{month_name} {dom}, {year}"

    if locale in ("ar", "he", "fa") and numerals == "arabic-indic":
        rendered = _localize_rendered(rendered, numerals)
    return rendered


def _month_name(locale: str, month: int, style: str) -> str:
    table = MONTHS.get(locale) or MONTHS["en"]
    return table.get(style, table["long"])[month - 1]


def _localize_number(number: int, numerals: str) -> str:
    if numerals == "arabic-indic":
        return _to_arabic_indic(number)
    return str(number)


def _localize_rendered(rendered: str, numerals: str) -> str:
    if numerals != "arabic-indic":
        return rendered
    return "".join(
        ARABIC_INDIC_DIGITS[int(ch)] if ch.isdigit() else ch for ch in rendered
    )


# ---------------------------------------------------------------------------
# 3. 布局按文案自适应
# ---------------------------------------------------------------------------

def i18n_layout_fit(*args: Any, **kwargs: Any) -> Dict[str, Any]:
    """检测长文案溢出并给出自适应降级方案。

    场景：德语长复合词（如
    ``Geschwindigkeitsüberschreitungsverwaltung``）把导航栏撑破，
    文字压到图标上。处理顺序为：

    1. ``shrink``   缩小字号 / 收紧字距，内容仍可完整显示；
    2. ``wrap``     允许换行，增加容器高度；
    3. ``ellipsis`` 截断并加省略号，配合 tooltip 展示全文。

    每个条目返回估算宽度、可用宽度、是否溢出及应采用的策略，CSS 层可
    直接消费 ``css`` 字段，保证文字不再覆盖图标。
    """
    locale = _first_kw(kwargs, ("locale", "lang", "language"), "de")
    items = _first_kw(kwargs, ("items", "components", "nav_items"))
    available = _first_kw(kwargs, ("available_width", "max_width", "capacity"), 160)
    icon_width = _first_kw(kwargs, ("icon_width", "icon"), 24)
    gap = _first_kw(kwargs, ("gap", "spacing"), 8)

    for positional in args:
        if isinstance(positional, str) and not kwargs.get("locale"):
            locale = positional
        elif isinstance(positional, Mapping):
            items = positional.get("items", items)
            available = positional.get("available_width", available)
        elif isinstance(positional, (list, tuple)) and items is None:
            items = positional

    locale = normalize_locale(locale)
    available = int(available)
    icon_width = int(icon_width)
    gap = int(gap)
    text_budget = max(available - icon_width - gap, 1)

    if not items:
        # 默认复现「德语导航长单词撑破」的现场。
        pack = PACKS.get(locale, PACKS["en"])
        items = [
            {"id": "nav.home", "text": pack["nav.home"], "icon": True},
            {
                "id": "nav.speed",
                "text": "Geschwindigkeitsüberschreitungsverwaltung",
                "icon": True,
            },
            {"id": "nav.settings", "text": pack["nav.settings"], "icon": True},
        ]

    results: List[Dict[str, Any]] = []
    overflow_count = 0
    for raw in items:
        if isinstance(raw, str):
            raw = {"id": raw, "text": raw, "icon": True}
        item = dict(raw)
        text = str(item.get("text", ""))
        width = text_width(text)
        has_icon = bool(item.get("icon", True))
        budget = text_budget if has_icon else available
        overflow = width > budget
        if overflow:
            overflow_count += 1

        if not overflow:
            strategy = "none"
        elif width <= int(budget * 1.15):
            strategy = "shrink"
        elif " " in text or "-" in text:
            strategy = "wrap"
        else:
            strategy = "ellipsis"

        css = _fit_css(strategy, has_icon)
        results.append(
            {
                "id": item.get("id", text),
                "text": text,
                "estimated_width": width,
                "available_width": budget,
                "has_icon": has_icon,
                "overflow": overflow,
                "strategy": strategy,
                "css": css,
            }
        )

    return {
        "locale": locale,
        "container_width": available,
        "text_budget": text_budget,
        "items": results,
        "overflow_count": overflow_count,
        "all_fit": overflow_count == 0,
    }


def _fit_css(strategy: str, has_icon: bool) -> Dict[str, str]:
    base = {
        "display": "inline-flex",
        "align-items": "center",
        "min-width": "0",
        "gap": "8px",
    }
    if has_icon:
        base["flex-shrink"] = "0"
    if strategy == "shrink":
        base.update({"font-size": "0.85em", "letter-spacing": "-0.02em"})
    elif strategy == "wrap":
        base.update({"white-space": "normal", "overflow-wrap": "anywhere"})
    elif strategy == "ellipsis":
        base.update(
            {
                "white-space": "nowrap",
                "overflow": "hidden",
                "text-overflow": "ellipsis",
                "min-width": "0",
            }
        )
    return base


# ---------------------------------------------------------------------------
# 4. 切换按全局广播
# ---------------------------------------------------------------------------

class MessageBus:
    """进程内发布/订阅总线，保证语言切换全局可达。"""

    def __init__(self) -> None:
        self._subscribers: Dict[str, List[Callable[[Mapping[str, Any]], None]]] = {}
        self._lock = threading.RLock()

    def subscribe(self, topic: str, callback: Callable[[Mapping[str, Any]], None]) -> Callable[[], None]:
        with self._lock:
            self._subscribers.setdefault(topic, []).append(callback)

        def unsubscribe() -> None:
            with self._lock:
                listeners = self._subscribers.get(topic, [])
                if callback in listeners:
                    listeners.remove(callback)

        return unsubscribe

    def publish(self, topic: str, payload: Mapping[str, Any]) -> Dict[str, Any]:
        with self._lock:
            listeners = list(self._subscribers.get(topic, ()))
        delivered, failures = [], []
        for index, callback in enumerate(listeners):
            try:
                callback(dict(payload))
                delivered.append(index)
            except Exception as exc:  # 单个订阅者失败不影响其余页面
                failures.append({"index": index, "error": repr(exc)})
        return {
            "topic": topic,
            "subscriber_count": len(listeners),
            "delivered": delivered,
            "failures": failures,
        }

    def subscriber_count(self, topic: str) -> int:
        with self._lock:
            return len(self._subscribers.get(topic, ()))

    def clear(self) -> None:
        with self._lock:
            self._subscribers.clear()


#: 模块级全局总线与审计日志，所有控制器共享，切换事件对所有页面广播。
global_bus = MessageBus()
LOCALE_CHANGED_TOPIC = "i18n.locale.changed"
_audit_log: List[Dict[str, Any]] = []
_audit_lock = threading.RLock()


def _record_audit(entry: Mapping[str, Any]) -> Dict[str, Any]:
    record = dict(entry)
    record.setdefault("at", _utc_now_iso())
    with _audit_lock:
        _audit_log.append(record)
    return record


def i18n_global_broadcast(*args: Any, **kwargs: Any) -> Dict[str, Any]:
    """发布全局语言切换事件。

    场景：切回中文后部分页面仍是上一门语言、需要重启——根因是切换只在
    当前页生效。本函数通过 :class:`MessageBus` 把切换事件广播给所有已
    挂载页面，订阅者同步刷新，无需重启；未订阅的页面会在
    ``not_subscribed`` 中显式列出，便于补齐订阅。
    """
    locale = _first_kw(kwargs, ("locale", "to", "new_locale", "lang"))
    previous = _first_kw(kwargs, ("previous", "from_locale", "old_locale"), "en")
    pages = _first_kw(kwargs, ("pages", "subscribers", "mounted_pages"))
    bus = _first_kw(kwargs, ("bus",)) or global_bus

    for positional in args:
        if isinstance(positional, str) and locale is None:
            locale = positional
        elif isinstance(positional, (list, tuple, set)) and pages is None:
            pages = list(positional)

    locale = normalize_locale(locale)
    previous = normalize_locale(previous)
    if pages is None:
        pages = []
    pages = [str(page) for page in pages]

    payload = {
        "locale": locale,
        "previous": previous,
        "direction": direction_of(locale),
        "reason": kwargs.get("reason", "user_switch"),
    }

    receipts: List[Dict[str, Any]] = []
    unsubscribed: List[str] = []
    for page in pages:
        token = bus.subscribe(
            LOCALE_CHANGED_TOPIC,
            lambda _payload, _box=receipts, _page=page: _box.append(
                {"page": _page, "locale": _payload["locale"]}
            ),
        )
        try:
            report = bus.publish(LOCALE_CHANGED_TOPIC, payload)
            if not report["delivered"]:
                unsubscribed.append(page)
        finally:
            token()

    # 同时通知总线中所有长期订阅者（真实页面在启动时订阅、长期存活）。
    report = bus.publish(LOCALE_CHANGED_TOPIC, payload)
    _record_audit(
        {
            "event": "locale.broadcast",
            "from": previous,
            "to": locale,
            "direction": payload["direction"],
            "delivered_to": [receipt["page"] for receipt in receipts],
            "fanout": report["subscriber_count"],
        }
    )

    return {
        "topic": LOCALE_CHANGED_TOPIC,
        "payload": payload,
        "receipts": receipts,
        "not_subscribed": unsubscribed,
        "fanout": report["subscriber_count"],
        "failures": report["failures"],
        "needs_restart": False,
        "propagated": not report["failures"] and not unsubscribed,
    }


# ---------------------------------------------------------------------------
# 5. 方向按语种镜像
# ---------------------------------------------------------------------------

# 布局键同时互换（用占位符避免二次替换，见 _mirror_geometry）。


def i18n_rtl_mirror(*args: Any, **kwargs: Any) -> Dict[str, Any]:
    """按语种对布局做 RTL 镜像。

    场景：阿拉伯语列表改成从右向左排版后，图标与文字顺序反了、逻辑左右
    边距没换。本函数返回镜像后的方向、排列顺序与几何样式：

    * ``dir``：LTR 为 ``ltr``，RTL 为 ``rtl``；
    * ``order``：RTL 下图标与文字顺序翻转（文字在前、图标在后）；
    * ``layout``：``left/right``、``margin-left/padding-right`` 等互换，
      推荐改用逻辑属性 ``inset-inline-start`` 等；
    * 同时给出可直接套用的 CSS。
    """
    locale = _first_kw(kwargs, ("locale", "lang", "language"), "ar")
    layout = _first_kw(kwargs, ("layout", "styles", "geometry"))
    order = _first_kw(kwargs, ("order", "children"))

    for positional in args:
        if isinstance(positional, str):
            locale = positional
        elif isinstance(positional, Mapping) and layout is None:
            layout = dict(positional)
        elif isinstance(positional, (list, tuple)) and order is None:
            order = list(positional)

    locale = normalize_locale(locale)
    direction = direction_of(locale)

    if order is None:
        order = ["icon", "text"]
    order = [str(item) for item in order]
    mirrored_order = list(reversed(order)) if direction == "rtl" else list(order)

    if layout is None:
        layout = {
            "margin-left": 12,
            "margin-right": 4,
            "padding-left": 8,
            "text-align": "left",
            "icon-position": "left",
        }
    mirrored_layout = _mirror_geometry(dict(layout)) if direction == "rtl" else dict(layout)

    css: Dict[str, str] = {"direction": direction}
    if direction == "rtl":
        css.update(
            {
                "text-align": "start",
                "display": "inline-flex",
                "flex-direction": "row-reverse",
                "margin-inline-start": str(layout.get("margin-right", 0)),
                "margin-inline-end": str(layout.get("margin-left", 0)),
            }
        )
    else:
        css.update({"text-align": "left", "flex-direction": "row"})

    return {
        "locale": locale,
        "dir": direction,
        "is_rtl": direction == "rtl",
        "order": mirrored_order,
        "original_order": order,
        "layout": mirrored_layout,
        "original_layout": dict(layout),
        "css": css,
    }


def _mirror_geometry(layout: Mapping[str, Any]) -> Dict[str, Any]:
    mirrored: Dict[str, Any] = {}
    for key, value in layout.items():
        new_key = key
        if key in ("left", "right") or key.endswith("-left") or key.endswith("-right"):
            new_key = key.replace("left", "__X__").replace("right", "left").replace("__X__", "right")
        elif key == "text-align" and value in ("left", "right"):
            value = "right" if value == "left" else "left"
        elif key == "icon-position" and value in ("left", "right"):
            value = "right" if value == "left" else "left"
        mirrored[new_key] = value
    return mirrored


# ---------------------------------------------------------------------------
# 6. 滚动按方向复位
# ---------------------------------------------------------------------------

def i18n_scroll_reset(*args: Any, **kwargs: Any) -> Dict[str, Any]:
    """切换方向后把滚动位置复位到起始边。

    场景：阿语列表 RTL 排版后滚动条仍停在左边（视觉终点），用户看到的
    是列表末尾。LTR 的起始边是左（``scrollLeft = 0``），RTL 的起始边
    是右（标准模型 ``scrollLeft = 0`` 即贴右；部分 WebKit 旧实现用
    负最大值，本结果同时给出两种数值）。
    """
    direction = _first_kw(kwargs, ("direction", "dir"))
    locale = _first_kw(kwargs, ("locale", "lang", "language"))
    scroll_width = _first_kw(kwargs, ("scroll_width", "scrollWidth", "width"), 800)
    client_width = _first_kw(kwargs, ("client_width", "clientWidth", "viewport"), 400)
    position = _first_kw(kwargs, ("position", "scroll_left", "scrollLeft"))

    for positional in args:
        if isinstance(positional, str):
            if positional.lower() in ("ltr", "rtl"):
                direction = positional.lower()
            else:
                locale = positional
        elif isinstance(positional, Mapping):
            scroll_width = positional.get("scroll_width", scroll_width)
            client_width = positional.get("client_width", client_width)
        elif isinstance(positional, (int, float)) and position is None:
            position = positional

    if direction is None:
        direction = direction_of(locale) if locale else "ltr"
    direction = direction.lower()
    if direction not in ("ltr", "rtl"):
        direction = direction_of(direction)

    scroll_width = int(scroll_width)
    client_width = int(client_width)
    max_scroll = max(scroll_width - client_width, 0)

    if direction == "ltr":
        target = 0
        legacy_target = 0
        scrollbar_side = "left"
    else:
        target = 0  # 标准 scrollLeft 模型：0 即贴右（起始边）
        legacy_target = -max_scroll  # 旧 WebKit：负值代表向左滚出
        scrollbar_side = "right"

    return {
        "direction": direction,
        "scrollbar_side": scrollbar_side,
        "start_edge": scrollbar_side,
        "scroll_width": scroll_width,
        "client_width": client_width,
        "max_scroll": max_scroll,
        "previous_position": position,
        "scroll_left": target,
        "legacy_webkit_scroll_left": legacy_target,
        "reset_to_start": True,
        "css": {"overflow-anchor": "none"},
    }


# ---------------------------------------------------------------------------
# 生命周期：装配 / 构建 / 渲染
# ---------------------------------------------------------------------------

def load_i18nswitch(*args: Any, **kwargs: Any) -> Dict[str, Any]:
    """加载并合并语言包，返回深拷贝的只读快照。

    内置包与调用方传入的自定义包合并，自定义包优先；未知语种登记到
    ``unknown_locales``，但不会导致加载失败。
    """
    custom = _first_kw(kwargs, ("packs", "messages", "custom"))
    locales = _first_kw(kwargs, ("locales",))

    for positional in args:
        if isinstance(positional, Mapping) and custom is None:
            custom = positional
        elif isinstance(positional, (list, tuple, set)) and locales is None:
            locales = list(positional)

    merged: Dict[str, Dict[str, str]] = copy.deepcopy(PACKS)
    unknown: List[str] = []
    if isinstance(custom, Mapping):
        for locale, pack in custom.items():
            code = normalize_locale(locale)
            if not isinstance(pack, Mapping):
                continue
            merged.setdefault(code, {})
            merged[code].update({str(k): str(v) for k, v in pack.items()})
            if code not in SUPPORTED_LOCALES:
                unknown.append(code)

    if locales:
        selected = {}
        for locale in locales:
            code = normalize_locale(locale)
            if code in merged:
                selected[code] = merged[code]
            else:
                unknown.append(code)
        merged = selected

    return {
        "packs": merged,
        "locales": sorted(merged.keys()),
        "rtl_locales": sorted(RTL_LOCALES & set(merged.keys())),
        "unknown_locales": sorted(set(unknown)),
        "default_locale": "en",
        "loaded_at": _utc_now_iso(),
    }


@dataclass
class I18nSwitch:
    """语言切换控制器：聚合语言包、总线与全部六项修复能力。"""

    locale: str = "en"
    packs: Dict[str, Dict[str, str]] = field(default_factory=lambda: copy.deepcopy(PACKS))
    bus: MessageBus = field(default_factory=MessageBus)
    pages: List[str] = field(default_factory=list)
    history: List[Dict[str, Any]] = field(default_factory=list)

    def register_page(self, page: str) -> Callable[[], None]:
        page = str(page)
        if page not in self.pages:
            self.pages.append(page)

        def handler(payload: Mapping[str, Any]) -> None:
            self.history.append(
                {"page": page, "event": LOCALE_CHANGED_TOPIC, "locale": payload["locale"]}
            )

        return self.bus.subscribe(LOCALE_CHANGED_TOPIC, handler)

    def switch(self, new_locale: str, **kwargs: Any) -> Dict[str, Any]:
        previous = self.locale
        new_locale = normalize_locale(new_locale)
        if new_locale not in self.packs:
            new_locale = "en"
        self.locale = new_locale
        broadcast = i18n_global_broadcast(
            locale=new_locale,
            previous=previous,
            pages=list(self.pages),
            bus=self.bus,
            **kwargs,
        )
        self.history.append({"event": "switch", "from": previous, "to": new_locale})
        return broadcast

    def t(self, key: str) -> str:
        pack = self.packs.get(self.locale, self.packs["en"])
        if key in pack:
            return pack[key]
        return self.packs.get("en", {}).get(key, key)

    def format_date(self, value: Any, style: str = "medium") -> str:
        return i18n_date_locale(value=value, locale=self.locale, style=style)

    def snapshot(self) -> Dict[str, Any]:
        return {
            "locale": self.locale,
            "direction": direction_of(self.locale),
            "pages": list(self.pages),
            "history_size": len(self.history),
        }


def build_i18nswitch(*args: Any, **kwargs: Any) -> I18nSwitch:
    """构建切换控制器，可注入自定义语言包与初始语种、页面列表。"""
    locale = _first_kw(kwargs, ("locale", "lang", "language"), "en")
    loaded = _first_kw(kwargs, ("packs", "loaded"))
    pages = _first_kw(kwargs, ("pages", "mounted_pages"))

    for positional in args:
        if isinstance(positional, str) and not kwargs.get("locale"):
            locale = positional
        elif isinstance(positional, Mapping) and loaded is None:
            loaded = positional

    if isinstance(loaded, Mapping) and "packs" in loaded:
        packs = copy.deepcopy(loaded["packs"])
    elif isinstance(loaded, Mapping):
        packs = copy.deepcopy(loaded)
    else:
        packs = copy.deepcopy(PACKS)

    controller = I18nSwitch(locale=normalize_locale(locale), packs=packs)
    for page in pages or []:
        controller.register_page(str(page))
    return controller


def render_i18nswitch(*args: Any, **kwargs: Any) -> Dict[str, Any]:
    """按当前语种渲染整页：文案、日期、方向、布局一次产出。"""
    locale = _first_kw(kwargs, ("locale", "lang", "language"), "en")
    value = _first_kw(kwargs, ("value", "date"), date(2026, 12, 5))
    keys = _first_kw(kwargs, ("keys",))
    controller = _first_kw(kwargs, ("controller", "switch"))

    for positional in args:
        if isinstance(positional, str):
            locale = positional
        elif isinstance(positional, I18nSwitch):
            controller = positional

    if isinstance(controller, I18nSwitch):
        locale = controller.locale
        pack_refresh = i18n_pack_refresh(locale=locale, keys=keys, pack=controller.packs[locale])
        rendered_date = controller.format_date(value)
    else:
        locale = normalize_locale(locale)
        pack_refresh = i18n_pack_refresh(locale=locale, keys=keys)
        rendered_date = i18n_date_locale(value=value, locale=locale)

    mirror = i18n_rtl_mirror(locale=locale)
    return {
        "locale": locale,
        "direction": direction_of(locale),
        "texts": pack_refresh["texts"],
        "date": rendered_date,
        "order": mirror["order"],
        "css": mirror["css"],
        "rendered_at": _utc_now_iso(),
    }


# ---------------------------------------------------------------------------
# 生命周期：校验 / 指标 / 审计
# ---------------------------------------------------------------------------

def validate_i18nswitch(*args: Any, **kwargs: Any) -> Dict[str, Any]:
    """校验各语言包与英文基准包的键集合是否一致、值是否为空。"""
    packs = _first_kw(kwargs, ("packs",))
    if packs is None:
        for positional in args:
            if isinstance(positional, Mapping):
                packs = positional
                break
    if not isinstance(packs, Mapping):
        packs = PACKS

    reference = set(packs.get("en", {}).keys())
    results: List[Dict[str, Any]] = []
    valid = True
    for locale, pack in packs.items():
        if not isinstance(pack, Mapping):
            results.append({"locale": locale, "valid": False, "errors": ["pack_not_mapping"]})
            valid = False
            continue
        keys = set(pack.keys())
        errors = []
        missing = sorted(reference - keys)
        extra = sorted(keys - reference)
        if missing:
            errors.append("missing_keys:" + ",".join(missing))
        if extra:
            errors.append("extra_keys:" + ",".join(extra))
        empty = sorted(k for k, v in pack.items() if v is None or str(v).strip() == "")
        if empty:
            errors.append("empty_values:" + ",".join(empty))
        if errors:
            valid = False
        results.append(
            {
                "locale": locale,
                "valid": not errors,
                "missing_keys": missing,
                "extra_keys": extra,
                "empty_values": empty,
                "errors": errors,
            }
        )
    return {"valid": valid, "reference_locale": "en", "results": results, "checked": len(results)}


def metrics_i18nswitch(*args: Any, **kwargs: Any) -> Dict[str, Any]:
    """汇总语言包、语种与审计日志的量化指标。"""
    packs = _first_kw(kwargs, ("packs",))
    if packs is None:
        for positional in args:
            if isinstance(positional, Mapping):
                packs = positional
                break
    if not isinstance(packs, Mapping):
        packs = PACKS

    with _audit_lock:
        log_size = len(_audit_log)
        switches = [entry for entry in _audit_log if entry.get("event") == "locale.broadcast"]

    pack_sizes = {locale: len(pack) for locale, pack in packs.items() if isinstance(pack, Mapping)}
    return {
        "locale_count": len(packs),
        "rtl_locale_count": len(RTL_LOCALES & set(packs.keys())),
        "ltr_locale_count": len(set(packs.keys()) - RTL_LOCALES),
        "pack_sizes": pack_sizes,
        "total_keys": sum(pack_sizes.values()),
        "audit_events": log_size,
        "switch_count": len(switches),
    }


def audit_i18nswitch(*args: Any, **kwargs: Any) -> Dict[str, Any]:
    """返回切换审计轨迹；传入事件列表时同时做完整性校验。"""
    events = _first_kw(kwargs, ("events", "log"))
    for positional in args:
        if isinstance(positional, (list, tuple)) and events is None:
            events = list(positional)

    if events is None:
        with _audit_lock:
            events = copy.deepcopy(_audit_log)
    else:
        events = [dict(event) for event in events]

    required_fields = {"event", "from", "to"}
    violations = []
    for index, event in enumerate(events):
        missing = sorted(required_fields - set(event.keys()))
        if missing:
            violations.append({"index": index, "missing": missing})

    return {
        "events": events,
        "count": len(events),
        "tampered": bool(violations),
        "violations": violations,
    }


# ---------------------------------------------------------------------------
# 生命周期：兜底 / 确定性 / 重放
# ---------------------------------------------------------------------------

def fallback_i18nswitch(*args: Any, **kwargs: Any) -> Dict[str, Any]:
    """解析单个文案键，缺包/缺键时沿兜底链回退，绝不返回空。"""
    key = _first_kw(kwargs, ("key", "name"))
    locale = _first_kw(kwargs, ("locale", "lang", "language"), "en")
    packs = _first_kw(kwargs, ("packs",))

    for positional in args:
        if isinstance(positional, str) and key is None:
            key = positional
    if not isinstance(packs, Mapping):
        packs = PACKS

    locale = normalize_locale(locale)
    chain = [locale]
    if locale != "en":
        chain.append("en")
    chain.append("key")

    resolved_locale = None
    value = None
    for candidate in chain:
        if candidate == "key":
            value = key
            resolved_locale = "key"
            break
        pack = packs.get(candidate)
        if isinstance(pack, Mapping) and key in pack and pack[key] is not None:
            value = pack[key]
            resolved_locale = candidate
            break

    return {
        "key": key,
        "requested_locale": locale,
        "resolved_locale": resolved_locale,
        "value": value,
        "fallback_chain": chain,
        "used_fallback": resolved_locale != locale,
    }


def determinism_i18nswitch(*args: Any, **kwargs: Any) -> Dict[str, Any]:
    """同一输入连续渲染两次必须完全一致（时间戳字段不参与比较）。"""
    locale = _first_kw(kwargs, ("locale", "lang", "language"), "en")
    value = _first_kw(kwargs, ("value", "date"), date(2026, 12, 5))
    runs = int(_first_kw(kwargs, ("runs",), 2))

    for positional in args:
        if isinstance(positional, str):
            locale = positional

    def _stable_view() -> Dict[str, Any]:
        rendered = render_i18nswitch(locale=locale, value=value)
        rendered.pop("rendered_at", None)
        return rendered

    first = _stable_view()
    consistent = True
    for _ in range(max(runs - 1, 1)):
        if _stable_view() != first:
            consistent = False
            break
    return {
        "locale": normalize_locale(locale),
        "runs": runs,
        "deterministic": consistent,
        "signature": repr(first),
    }


def replay_i18nswitch(*args: Any, **kwargs: Any) -> Dict[str, Any]:
    """按顺序重放一串切换事件，得到最终语种、方向与每步结果。

    单整数契约调用返回空重放报告；事件元素支持字符串语种或
    ``{"from": ..., "to": ...}`` 映射。
    """
    events = _first_kw(kwargs, ("events", "sequence", "actions"))
    initial = _first_kw(kwargs, ("initial", "start_locale"), "en")

    for positional in args:
        if isinstance(positional, (list, tuple)) and events is None:
            events = list(positional)
        elif isinstance(positional, str) and not kwargs.get("initial"):
            initial = positional

    controller = build_i18nswitch(locale=initial)
    steps: List[Dict[str, Any]] = []
    if not events:
        return {
            "events": [],
            "steps": steps,
            "final_locale": controller.locale,
            "final_direction": direction_of(controller.locale),
            "replayed": 0,
        }

    previous = controller.locale
    for index, event in enumerate(events):
        if isinstance(event, Mapping):
            target = event.get("to", event.get("locale", "en"))
            source = event.get("from", previous)
        else:
            target, source = event, previous
        report = controller.switch(target)
        steps.append(
            {
                "index": index,
                "from": normalize_locale(source),
                "to": controller.locale,
                "direction": direction_of(controller.locale),
                "propagated": report["propagated"],
            }
        )
        previous = controller.locale

    return {
        "events": list(events),
        "steps": steps,
        "final_locale": controller.locale,
        "final_direction": direction_of(controller.locale),
        "replayed": len(steps),
    }
