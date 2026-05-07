"""
预览图精选引擎：从候选帧池中按配额和时间分布选出最佳帧。

策略：
  1. 将视频时长分为 N 个时间段（N = 期望的缩略图总数）
  2. 每个时间段内，对每种类型独立选取 confidence 最高的候选
  3. 若某时间段内没有某类型的候选，则从相邻时间段借用配额
  4. 最终保证时间覆盖均匀 + 人脸候选有优先
"""

import math
from collections import defaultdict
from core.candidate import FrameCandidate


def select_best(
    candidates: list[FrameCandidate],
    quotas: dict[str, int],
    duration: float,
    total: int,
) -> list[FrameCandidate]:
    """
    从候选帧池中按配额精选。

    Args:
        candidates: 所有候选帧列表
        quotas: {type: count} 每种类型的期望数量
        duration: 视频时长（秒）
        total: 缩略图总数

    Returns:
        精选后的候选帧列表
    """
    if not candidates or duration <= 0:
        return []

    # 创建时间段桶
    num_buckets = total
    bucket_span = duration / num_buckets

    # 按时段分桶，每个桶内按类型分组
    buckets: list[dict[str, list[FrameCandidate]]] = [
        defaultdict(list) for _ in range(num_buckets)
    ]

    for c in candidates:
        bucket_idx = min(int(c.timestamp / bucket_span), num_buckets - 1)
        buckets[bucket_idx][c.type].append(c)

    # 每个桶内每种类型按 confidence 排序
    for bucket in buckets:
        for t in bucket:
            bucket[t].sort(key=lambda c: c.confidence, reverse=True)

    # 按配额选取
    selected: list[FrameCandidate] = []
    # 记录每种类型已选数量
    type_counts: dict[str, int] = defaultdict(int)
    # 设置优先顺序：face_closeup 优先于其他
    type_order = sorted(quotas.keys(), key=lambda t: (0 if "face" in t else 1))

    # 第一轮：从每个桶中按类型配额挑选最佳
    for bucket_idx, bucket in enumerate(buckets):
        # 当前桶的配额（按比例分配）
        for ctype in type_order:
            quota = quotas.get(ctype, 0)
            if quota <= 0:
                continue
            # 每个桶分配该类型的配额（剩余可分配数 / 剩余桶数）
            remaining = quota - type_counts[ctype]
            remaining_buckets = num_buckets - bucket_idx
            bucket_quota = max(1, math.ceil(remaining / remaining_buckets)) if remaining_buckets > 0 else 0
            bucket_quota = min(bucket_quota, remaining)

            for _ in range(bucket_quota):
                if bucket[ctype]:
                    best = bucket[ctype].pop(0)
                    selected.append(best)
                    type_counts[ctype] += 1

    # 第二轮：填充不足的配额
    remaining_candidates = []
    for bucket in buckets:
        for ctype in bucket:
            remaining_candidates.extend(bucket[ctype])

    remaining_candidates.sort(key=lambda c: c.confidence, reverse=True)

    for c in remaining_candidates:
        if len(selected) >= total:
            break
        ctype = c.type
        quota = quotas.get(ctype, 0)
        if type_counts[ctype] < quota:
            selected.append(c)
            type_counts[ctype] += 1

    # 第三轮：如果还不够总数，用任意类型填充
    if len(selected) < total:
        remaining_candidates.sort(key=lambda c: c.confidence, reverse=True)
        for c in remaining_candidates:
            if len(selected) >= total:
                break
            if c not in selected:
                selected.append(c)

    selected.sort(key=lambda c: c.timestamp)
    return selected[:total]
