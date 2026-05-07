"""共享配置模块：加载、读取、更新 config.yaml，保持 Engine 单例同步。"""

import os
import yaml
import copy

_config = None


def _config_path():
    return os.path.join(os.path.dirname(__file__), "config.yaml")


def load_config():
    global _config
    with open(_config_path(), "r", encoding="utf-8") as f:
        _config = yaml.safe_load(f)
    return _config


def get_config():
    if _config is None:
        load_config()
    return copy.deepcopy(_config)


def update_config(data):
    """深度合并配置，写回 yaml，同步更新 Engine 单例的路径属性。"""
    global _config
    if _config is None:
        load_config()
    _deep_merge(_config, data)
    with open(_config_path(), "w", encoding="utf-8") as f:
        yaml.dump(_config, f, allow_unicode=True, default_flow_style=False, sort_keys=False)
    if "paths" in data:
        try:
            from api.folders import _engine
            if "video_root" in data["paths"]:
                _engine.video_root = data["paths"]["video_root"]
            if "preview_dir" in data["paths"]:
                _engine.preview_dir = data["paths"]["preview_dir"]
        except ImportError:
            pass


def _deep_merge(base, updates):
    for k, v in updates.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _deep_merge(base[k], v)
        else:
            base[k] = v
