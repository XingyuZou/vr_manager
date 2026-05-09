"""StashDB GraphQL 客户端：按 hash / 番号查询场景元数据 + 下载图片。"""
import os
import json
import struct
import time
import urllib.request
import urllib.error
from core.logger import get
log = get(__name__)

# 缓存：进程内避免重复 API 调用
_cache: dict[str, dict | None] = {}


def _api_key():
    from config import get_config
    return get_config().get("stashdb", {}).get("api_key", "")


def _endpoint():
    from config import get_config
    return get_config().get("stashdb", {}).get("endpoint", "https://stashdb.org/graphql")


def _graphql(query: str, variables: dict) -> dict | None:
    api_key = _api_key()
    if not api_key:
        log.info("[StashDB] No API key configured")
        return None

    payload = json.dumps({"query": query, "variables": variables}).encode("utf-8")
    req = urllib.request.Request(
        _endpoint(),
        data=payload,
        headers={
            "Content-Type": "application/json",
            "ApiKey": api_key,
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")[:500]
        log.info(f"[StashDB] HTTP {e.code}: {body}")
        return None
    except Exception as e:
        log.error(f"[StashDB] Request failed: {e}")
        return None


def _metadata_dir():
    from config import get_config
    preview_dir = get_config()["paths"]["preview_dir"]
    return os.path.join(os.path.dirname(preview_dir), "metadata")


def _download_image(url: str, save_path: str) -> bool:
    """下载图片到本地，已存在则跳过。"""
    os.makedirs(os.path.dirname(save_path), exist_ok=True)
    if os.path.isfile(save_path):
        return True
    api_key = _api_key()
    headers = {"ApiKey": api_key} if api_key else {}
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            with open(save_path, "wb") as f:
                f.write(resp.read())
        return True
    except Exception as e:
        log.error(f"[StashDB] Download failed {url}: {e}")
        return False


def _oshash(filepath: str) -> str | None:
    """计算文件的 OpenSubtitles hash（头尾各 64KB）。"""
    try:
        size = os.path.getsize(filepath)
        if size < 65536 * 2:
            return None
        with open(filepath, "rb") as f:
            # 头 64KB
            head = f.read(65536)
            # 尾 64KB
            f.seek(-65536, os.SEEK_END)
            tail = f.read(65536)

        def _sum64(data):
            s = 0
            for i in range(0, len(data), 8):
                s += struct.unpack("<Q", data[i:i+8])[0]
            return s & 0xFFFFFFFFFFFFFFFF

        h = size + _sum64(head) + _sum64(tail)
        return f"{h:016x}"
    except Exception:
        return None


def _search_by_hash(hashes: list[str]) -> dict | None:
    """用 hash 列表查 StashDB，一次传多个 hash。"""
    if not hashes:
        return None
    query = """
    query SearchHash($input: SceneQueryInput!) {
        queryScenes(input: $input) {
            scenes {
                id title date details director code
                studio { id name }
                performers { performer { id name disambiguation aliases images { id url } } }
                images { id url }
            }
        }
    }
    """
    result = _graphql(query, {"input": {"fingerprints": {"value": hashes, "modifier": "INCLUDES"}}})
    if result and "data" in result:
        scenes = result["data"].get("queryScenes", {}).get("scenes", [])
        if scenes:
            log.info(f"[StashDB] Hash match ({len(hashes)} hashes tried)")
            return scenes[0]
    return None


def _search_by_code(code: str) -> dict | None:
    """用番号文本搜索 StashDB。"""
    query = """
    query SearchCode($input: SceneQueryInput!) {
        queryScenes(input: $input) {
            scenes {
                id title date details director code
                studio { id name }
                performers { performer { id name disambiguation aliases images { id url } } }
                images { id url }
            }
        }
    }
    """
    result = _graphql(query, {"input": {"text": code}})
    if result and "data" in result:
        scenes = result["data"].get("queryScenes", {}).get("scenes", [])
        if scenes:
            return scenes[0]
    return None


def fetch_scene(code: str, filepaths: list[str] | None = None) -> dict | None:
    """按番号/hash 查询 StashDB。hash 优先，番号兜底。"""
    cache_key = code
    if cache_key in _cache:
        return _cache[cache_key]

    scene = None
    method = ""

    # 1. Hash 优先
    if filepaths:
        hashes = []
        for fp in filepaths:
            h = _oshash(fp)
            if h:
                hashes.append(h)
        if hashes:
            scene = _search_by_hash(hashes)
            method = "hash"

    # 2. 番号兜底
    if not scene:
        scene = _search_by_code(code)
        method = "code"

    if not scene:
        log.info(f"[StashDB] No scene found for {code}")
        _cache[cache_key] = None
        return None

    log.info(f"[StashDB] Found {code} via {method}")

    # --- 构建 metadata ---
    meta_dir = _metadata_dir()

    cover_local = None
    images = scene.get("images") or []
    if images:
        cover_url = images[0].get("url")
        if cover_url:
            safe_code = code.replace("/", "_").replace("\\", "_")
            cover_path = os.path.join(meta_dir, "covers", f"{safe_code}.jpg")
            if _download_image(cover_url, cover_path):
                cover_local = cover_path

    performers = []
    avatars = {}
    for pa in scene.get("performers") or []:
        p = pa.get("performer") or {}
        uuid = p.get("id", "") or ""
        name = p.get("name", "") or ""
        if not uuid or not name:
            continue
        aliases = p.get("aliases") or []
        performers.append({"id": uuid, "name": name, "aliases": aliases})

        p_images = p.get("images") or []
        if p_images:
            avatar_url = p_images[0].get("url")
            if avatar_url:
                avatar_path = os.path.join(meta_dir, "avatars", f"{uuid}.jpg")
                if _download_image(avatar_url, avatar_path):
                    avatars[uuid] = avatar_path

    metadata = {
        "title": scene.get("title", ""),
        "date": scene.get("date", ""),
        "studio": (scene.get("studio") or {}).get("name", ""),
        "director": scene.get("director", ""),
        "details": scene.get("details", ""),
        "performers": performers,
        "cover": cover_local,
        "avatars": avatars,
    }
    _cache[cache_key] = metadata
    log.info(f"[StashDB] Fetched {code}: {len(performers)} performers, "
          f"cover={'yes' if cover_local else 'no'}")
    return metadata


def clear_cache():
    _cache.clear()