import pytest
import web.i18nswitch as mod

CASES = [
    ("i18n_pack_refresh", (1,)),
    ("i18n_date_locale", (1,)),
    ("i18n_layout_fit", (1,)),
    ("i18n_global_broadcast", (1,)),
    ("i18n_rtl_mirror", (1,)),
    ("i18n_scroll_reset", (1,)),
    ("load_i18nswitch", (1,)),
    ("build_i18nswitch", (1,)),
    ("render_i18nswitch", (1,)),
    ("validate_i18nswitch", (1,)),
    ("metrics_i18nswitch", (1,)),
    ("audit_i18nswitch", (1,)),
    ("fallback_i18nswitch", (1,)),
    ("determinism_i18nswitch", (1,)),
    ("replay_i18nswitch", (1,)),
]

@pytest.mark.parametrize("fn_name,args", CASES)
def test_contract(fn_name, args):
    fn = getattr(mod, fn_name)
    assert fn(*args) is not None
