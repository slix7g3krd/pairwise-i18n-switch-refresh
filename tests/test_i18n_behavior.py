"""六个线上问题的行为级回归测试。

契约测试只保证入口可调用；这里验证每个修复点的真实语义：
文案刷新、区域日期、布局自适应、全局广播、RTL 镜像、滚动复位，
以及生命周期函数的兜底、确定性与重放。
"""

from datetime import date

import pytest

import web.i18nswitch as mod


# 1. 文案按语言包刷新 ----------------------------------------------------

def test_pack_refresh_covers_dialog_and_table_headers():
    result = mod.i18n_pack_refresh("en")
    texts = result["texts"]
    # 按钮、弹窗标题、表头全部随语言包变成英文，不残留中文。
    assert texts["button.confirm"] == "Confirm"
    assert texts["dialog.title"] == "Confirm action"
    assert texts["table.header.updated_at"] == "Updated at"
    assert result["fully_refreshed"] is True


def test_pack_refresh_german_and_arabic_packs():
    de = mod.i18n_pack_refresh("de")
    assert de["texts"]["dialog.title"] == "Aktion bestätigen"
    ar = mod.i18n_pack_refresh("ar")
    assert ar["direction"] == "rtl"
    assert ar["texts"]["nav.home"] == "الرئيسية"


def test_pack_refresh_missing_key_falls_back_instead_of_stale_text():
    result = mod.i18n_pack_refresh(locale="fr", pack={"button.confirm": "OK"}, keys=[
        "button.confirm", "dialog.title",
    ])
    assert result["texts"]["button.confirm"] == "OK"
    # 自定义包缺失的键回退英文，而不是保留上一门语言的旧值。
    assert result["texts"]["dialog.title"] == "Confirm action"
    assert result["missing_keys"] == ["dialog.title"]


# 2. 日期按区域格式化 ----------------------------------------------------

@pytest.mark.parametrize(
    "locale, expected",
    [
        ("zh", "2026年12月5日"),
        ("ja", "2026年12月5日"),
        ("en", "December 5, 2026"),
        ("de", "5. Dezember 2026"),
        ("fr", "5 décembre 2026"),
    ],
)
def test_date_locale_medium_styles(locale, expected):
    assert mod.i18n_date_locale(date(2026, 12, 5), locale=locale) == expected


def test_date_locale_arabic_uses_indic_digits():
    rendered = mod.i18n_date_locale(date(2026, 12, 5), locale="ar")
    # 阿拉伯-印度数字 ٥ (5), ٢٠٢٦ (2026)，且不含拉丁数字。
    assert "٥" in rendered
    assert "٢٠٢٦" in rendered
    # 不含拉丁（ASCII）数字，月份名与顺序按阿语区域约定。
    assert not any("0" <= ch <= "9" for ch in rendered)


def test_date_locale_short_styles_follow_region_order():
    assert mod.i18n_date_locale(date(2026, 12, 5), locale="en", style="short") == "12/05/2026"
    assert mod.i18n_date_locale(date(2026, 12, 5), locale="de", style="short") == "05.12.2026"
    assert mod.i18n_date_locale("2026-12-05", locale="zh", style="short") == "2026年12月5日"


def test_date_locale_unknown_locale_falls_back_to_english_convention():
    rendered = mod.i18n_date_locale("2026-12-05", locale="xx-XX")
    assert rendered == "December 5, 2026"
    assert mod.i18n_date_locale((2026, 12, 5), locale="zh") == "2026年12月5日"


# 3. 布局按文案自适应 ----------------------------------------------------

def test_layout_fit_detects_overflow_and_picks_strategy():
    # 窄导航槽位（图标 24 + 间距 8 后文案预算仅 28），41 字符的德语
    # 复合词必然溢出，模拟「长单词撑破导航、压到图标」的现场。
    result = mod.i18n_layout_fit(
        locale="de",
        items=[{"id": "nav.speed", "text": "Geschwindigkeitsüberschreitungsverwaltung", "icon": True}],
        available_width=60,
    )
    item = result["items"][0]
    assert item["overflow"] is True
    assert item["strategy"] in {"shrink", "wrap", "ellipsis"}
    # 长复合词没有空格可换行，应走省略号而不是压到图标上。
    assert item["strategy"] == "ellipsis"
    assert item["css"]["text-overflow"] == "ellipsis"


def test_layout_fit_short_text_needs_no_change():
    result = mod.i18n_layout_fit(
        locale="en",
        items=[{"id": "home", "text": "Home", "icon": True}],
        available_width=160,
    )
    assert result["all_fit"] is True
    assert result["items"][0]["strategy"] == "none"


# 4. 切换按全局广播 ------------------------------------------------------

def test_global_broadcast_reaches_all_registered_pages():
    bus = mod.MessageBus()
    got = []
    bus.subscribe(mod.LOCALE_CHANGED_TOPIC, lambda payload: got.append(payload["locale"]))
    report = mod.i18n_global_broadcast(
        locale="zh", previous="en", pages=["home", "settings"], bus=bus
    )
    assert got == ["zh", "zh", "zh"]  # 长期订阅者 + 两个页面各收到一次
    assert report["needs_restart"] is False
    assert report["payload"]["direction"] == "ltr"


def test_controller_switch_broadcasts_without_restart():
    controller = mod.build_i18nswitch(locale="en")
    controller.register_page("dashboard")
    report = controller.switch("ar")
    assert controller.locale == "ar"
    assert report["propagated"] is True
    assert any(e["locale"] == "ar" for e in controller.history)


# 5. 方向按语种镜像 ------------------------------------------------------

def test_rtl_mirror_arabic_flips_order_and_geometry():
    result = mod.i18n_rtl_mirror(
        locale="ar",
        layout={"margin-left": 12, "margin-right": 4, "text-align": "left", "icon-position": "left"},
    )
    assert result["dir"] == "rtl"
    assert result["order"] == ["text", "icon"]
    assert result["layout"]["margin-left"] == 4
    assert result["layout"]["margin-right"] == 12
    assert result["layout"]["text-align"] == "right"
    assert result["layout"]["icon-position"] == "right"
    assert result["css"]["flex-direction"] == "row-reverse"


def test_ltr_layout_is_not_mirrored():
    result = mod.i18n_rtl_mirror(locale="en")
    assert result["dir"] == "ltr"
    assert result["order"] == ["icon", "text"]
    assert result["css"]["flex-direction"] == "row"


# 6. 滚动按方向复位 ------------------------------------------------------

def test_scroll_reset_ltr_goes_to_left_edge():
    result = mod.i18n_scroll_reset(direction="ltr", scroll_width=800, client_width=400, position=300)
    assert result["scrollbar_side"] == "left"
    assert result["scroll_left"] == 0
    assert result["reset_to_start"] is True


def test_scroll_reset_rtl_goes_to_right_edge():
    result = mod.i18n_scroll_reset(locale="ar", scroll_width=800, client_width=400, position=300)
    assert result["direction"] == "rtl"
    assert result["scrollbar_side"] == "right"
    # 标准模型 0 即贴右；旧 WebKit 用负最大值，两种数值都给出。
    assert result["scroll_left"] == 0
    assert result["legacy_webkit_scroll_left"] == -400


# 生命周期函数 -----------------------------------------------------------

def test_validate_detects_missing_and_empty_keys():
    packs = {
        "en": {"a": "A", "b": "B"},
        "de": {"a": "A"},               # 缺 b
        "fr": {"a": "A", "b": " ", "c": "C"},  # b 空值 + 多余 c
    }
    report = mod.validate_i18nswitch(packs=packs)
    assert report["valid"] is False
    by_locale = {r["locale"]: r for r in report["results"]}
    assert by_locale["de"]["missing_keys"] == ["b"]
    assert by_locale["fr"]["empty_values"] == ["b"]
    assert by_locale["fr"]["extra_keys"] == ["c"]


def test_fallback_chain_never_returns_empty():
    packs = {"en": {"greeting": "Hello"}}
    hit = mod.fallback_i18nswitch(key="greeting", locale="de", packs=packs)
    assert hit["value"] == "Hello"
    assert hit["used_fallback"] is True
    miss = mod.fallback_i18nswitch(key="unknown.key", locale="de", packs=packs)
    assert miss["value"] == "unknown.key"
    assert miss["resolved_locale"] == "key"


def test_determinism_across_repeated_renders():
    report = mod.determinism_i18nswitch(locale="ar", runs=3)
    assert report["deterministic"] is True


def test_replay_reaches_final_locale_and_direction():
    report = mod.replay_i18nswitch(events=["en", "de", "ar", "zh"], initial="zh")
    assert report["replayed"] == 4
    assert report["final_locale"] == "zh"
    assert [step["to"] for step in report["steps"]] == ["en", "de", "ar", "zh"]
    assert report["steps"][2]["direction"] == "rtl"


def test_load_and_metrics_round_trip():
    loaded = mod.load_i18nswitch(custom={"xx": {"button.confirm": "OK"}})
    assert "xx" in loaded["packs"]
    assert "xx" in loaded["unknown_locales"]
    metrics = mod.metrics_i18nswitch(packs=loaded["packs"])
    assert metrics["locale_count"] == len(loaded["packs"])
    assert metrics["rtl_locale_count"] >= 1
