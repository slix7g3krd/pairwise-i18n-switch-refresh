# pairwise-i18n-switch-refresh

## 领域

应用开发

## 主题

多语言切换与文案刷新

## 说明

文案按语言包、日期按区域、方向按语种。

## 目录

- `web/__init__.py`
- `web/i18nswitch.py`：15 个待实现函数，当前全部抛出 `NotImplementedError`
- `tests/test_i18nswitch.py`：15 个参数化用例
- `conftest.py`：把仓库根目录加入 `sys.path`

## 运行

```bash
python -m pytest -q
```

初始状态：15 个用例全部失败。
