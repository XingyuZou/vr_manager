"""
人脸识别插件：YuNet ONNX GPU 检测 + 特征提取 + 演员聚类。

使用 onnxruntime-gpu 进行真正的 GPU 推理。
"""

import os
import urllib.request
import numpy as np
import cv2
import hdbscan
from scipy.spatial.distance import squareform, pdist

from plugins.base import PreviewPlugin
from core.candidate import FrameCandidate
from core.lr180 import pixel_to_angles, equirect_to_rectilinear

MODEL_DIR = os.path.join(os.path.dirname(__file__), "models")
YUNET_URL = "https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx"
ARCFACE_URL = "https://github.com/facefusion/facefusion-assets/releases/download/models-3.0.0/arcface_w600k_r50.onnx"
# YuNet 输入尺寸
YUNET_INPUT_W = 640
YUNET_INPUT_H = 640
YUNET_STRIDES = [8, 16, 32]
YUNET_SCORE_THRESH = 0.7
YUNET_NMS_THRESH = 0.45


class FacePlugin(PreviewPlugin):
    name = "face_closeup"
    display_name = "人脸特写"
    version = "2.0.0"
    requires_gpu = True

    def on_load(self, context: dict) -> None:
        super().on_load(context)
        config = context.get("config", {})
        view = config.get("view", {})
        self.face_fov = view.get("face_fov", 65.0)
        self.gpu_enabled = context.get("gpu_enabled", True)

        os.makedirs(MODEL_DIR, exist_ok=True)
        self._init_onnx()
        self.all_embeddings: list[tuple[np.ndarray, int, float, np.ndarray, float]] = []
        # embedding, frame_index, timestamp, face_crop, confidence
        self._frame_count = 0
        self._total_faces = 0

    def _init_onnx(self):
        import onnxruntime as ort

        # 优先 DirectML（DX12 GPU 加速），回退 CPU
        providers = (["DmlExecutionProvider", "CPUExecutionProvider"]
                     if self.gpu_enabled else ["CPUExecutionProvider"])
        print(f"[Face] onnxruntime providers: {providers}")

        # 加载 YuNet 检测模型
        model_path = os.path.join(MODEL_DIR, "face_detection_yunet.onnx")
        if not os.path.exists(model_path):
            print(f"[Face] Downloading YuNet model to {model_path}...")
            urllib.request.urlretrieve(YUNET_URL, model_path)
            print("[Face] YuNet downloaded.")

        self.detect_sess = ort.InferenceSession(model_path, providers=providers)

        # 尝试加载 ArcFace 嵌入模型
        self.embed_sess = None
        embed_path = os.path.join(MODEL_DIR, "arcface.onnx")
        if not os.path.exists(embed_path):
            print(f"[Face] Downloading ArcFace model to {embed_path}...")
            try:
                urllib.request.urlretrieve(ARCFACE_URL, embed_path)
                print("[Face] ArcFace downloaded.")
            except Exception as e:
                print(f"[Face] ArcFace download failed: {e}")
        if os.path.exists(embed_path):
            try:
                self.embed_sess = ort.InferenceSession(embed_path, providers=providers)
                print("[Face] ArcFace embedder loaded (GPU)")
            except Exception as e:
                print(f"[Face] ArcFace load failed: {e}")

    def _detect_faces(self, hemisphere: np.ndarray) -> list[dict]:
        """用 YuNet ONNX (GPU) 检测人脸。"""
        h, w = hemisphere.shape[:2]
        scale_x = YUNET_INPUT_W / w
        scale_y = YUNET_INPUT_H / h

        input_tensor = cv2.resize(hemisphere, (YUNET_INPUT_W, YUNET_INPUT_H))
        input_tensor = input_tensor.astype(np.float32)
        input_tensor = np.transpose(input_tensor, (2, 0, 1))
        input_tensor = np.expand_dims(input_tensor, axis=0)

        input_name = self.detect_sess.get_inputs()[0].name
        outputs = self.detect_sess.run(None, {input_name: input_tensor})

        # YuNet 输出: 3个stride(8,16,32)，每组4个输出: cls, obj, bbox, kps
        return self._parse_yunet_outputs(outputs, scale_x, scale_y, w, h)

    def _parse_yunet_outputs(self, outputs, scale_x, scale_y, img_w, img_h):
        """解析 YuNet 多stride输出，合并并做 NMS。"""
        all_bboxes = []
        all_scores = []

        # 输出按类型分组，不是按 stride: cls_8,cls_16,cls_32, obj_8,..., bbox_8,..., kps_8,...
        num_strides = 3
        for s in range(num_strides):
            cls_out = outputs[s][0]           # cls_{stride}
            obj_out = outputs[s + 3][0]       # obj_{stride}
            bbox_out = outputs[s + 6][0]      # bbox_{stride}
            stride = YUNET_STRIDES[s]

            feat_w = YUNET_INPUT_W // stride
            feat_h = YUNET_INPUT_H // stride

            for fy in range(feat_h):
                for fx in range(feat_w):
                    idx = fy * feat_w + fx
                    if idx >= len(cls_out):
                        break
                    cls_score = float(cls_out[idx][0])
                    obj_score = float(obj_out[idx][0])
                    score = cls_score * obj_score
                    if score < YUNET_SCORE_THRESH:
                        continue

                    bx, by, bw_, bh = bbox_out[idx]
                    # YuNet 是相对于锚点的偏移量, 转换为像素坐标 (640x640空间)
                    px = (fx + bx) * stride
                    py = (fy + by) * stride
                    pw = bw_ * stride
                    ph = bh * stride

                    # 映射回原始半球图坐标
                    x1 = (px - pw / 2) / scale_x
                    y1 = (py - ph / 2) / scale_y
                    w1 = pw / scale_x
                    h1 = ph / scale_y

                    # 裁剪到图片范围
                    x1 = max(0, x1)
                    y1 = max(0, y1)
                    w1 = min(w1, img_w - x1)
                    h1 = min(h1, img_h - y1)

                    if w1 < 10 or h1 < 10:
                        continue

                    all_bboxes.append((x1, y1, w1, h1))
                    all_scores.append(score)

        # NMS
        if not all_bboxes:
            return []

        order = np.argsort(all_scores)[::-1]
        kept = []
        while len(order) > 0:
            i = order[0]
            kept.append({
                "bbox": all_bboxes[i],
                "score": all_scores[i],
            })
            if len(order) == 1:
                break
            # 计算 iou
            ix1, iy1, iw, ih = all_bboxes[i]
            iarea = iw * ih
            survivors = []
            for j in order[1:]:
                jx1, jy1, jw, jh = all_bboxes[j]
                ox1 = max(ix1, jx1)
                oy1 = max(iy1, jy1)
                ox2 = min(ix1 + iw, jx1 + jw)
                oy2 = min(iy1 + ih, jy1 + jh)
                ow = max(0, ox2 - ox1)
                oh = max(0, oy2 - oy1)
                inter = ow * oh
                jarea = jw * jh
                iou = inter / (iarea + jarea - inter + 1e-8)
                if iou < YUNET_NMS_THRESH:
                    survivors.append(j)
            order = np.array(survivors)

        return kept


    def _extract_embedding(self, face_crop: np.ndarray) -> np.ndarray | None:
        """提取人脸特征向量（GPU ArcFace）。无 GPU 时返回 None，不参与聚类。"""
        if self.embed_sess is None:
            return None
        blob = cv2.resize(face_crop, (112, 112))
        blob = blob.astype(np.float32) / 255.0
        blob = np.transpose(blob, (2, 0, 1))
        blob = (blob - 0.5) / 0.5
        blob = np.expand_dims(blob, axis=0)
        input_name = self.embed_sess.get_inputs()[0].name
        emb = self.embed_sess.run(None, {input_name: blob})[0]
        return emb.flatten()

    def score_frame(
        self,
        hemisphere: np.ndarray,
        frame_index: int,
        video_duration: float,
    ) -> list[FrameCandidate]:
        candidates = []
        h, w = hemisphere.shape[:2]
        timestamp = frame_index * self.context.get("config", {}).get("frame_interval", 2)

        faces = self._detect_faces(hemisphere)
        n_faces = len(faces)

        for fi, face in enumerate(faces):
            x, y, fw, fh = face["bbox"]
            score = face["score"]

            cx = int(x + fw / 2)
            cy = int(y + fh / 2)
            if fw < 20 or fh < 20:
                continue

            yaw, pitch = pixel_to_angles(cx, cy, w, h)
            # 局部 rectilinear 投影：纠正 equirect 畸变，ArcFace 需要正常透视脸
            face_roi = equirect_to_rectilinear(
                hemisphere, out_size=(224, 224), yaw=yaw, pitch=pitch, fov=45.0
            )
            embedding = self._extract_embedding(face_roi)

            candidate = FrameCandidate(
                type="face_closeup",
                confidence=score,
                frame_index=frame_index,
                timestamp=timestamp,
                yaw=yaw,
                pitch=pitch,
                fov=self.face_fov,
                bbox=(x, y, fw, fh),
                face_embedding=embedding,
            )
            candidates.append(candidate)

            if embedding is not None:
                self.all_embeddings.append((embedding, frame_index, timestamp, face_roi, score))

        if n_faces > 0:
            self._frame_count += 1
            self._total_faces += n_faces

        return candidates

    def cluster_actors(self) -> list[dict]:
        print(f"[Face] Video summary: {self._frame_count} frames with faces, "
              f"{self._total_faces} faces total, {len(self.all_embeddings)} embeddings")
        if len(self.all_embeddings) < 3:
            return []

        embeddings = np.array([e[0] for e in self.all_embeddings])
        norms = np.linalg.norm(embeddings, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        embeddings = embeddings / norms

        # HDBSCAN 自适应密度聚类 + 同一帧互斥约束
        frame_ids = np.array([e[1] for e in self.all_embeddings])
        dist_matrix = squareform(pdist(embeddings, metric='euclidean'))
        same_frame = frame_ids[:, None] == frame_ids[None, :]
        np.fill_diagonal(same_frame, False)
        dist_matrix[same_frame] = 1e6

        clusterer = hdbscan.HDBSCAN(
            min_cluster_size=3,
            min_samples=2,
            metric='precomputed',
            cluster_selection_epsilon=0.2,
        ).fit(dist_matrix)

        labels = clusterer.labels_
        probs = clusterer.probabilities_
        # 高置信度噪声点软分配到最近簇
        if hasattr(clusterer, 'all_points_membership_vectors_'):
            for i, label in enumerate(labels):
                if label == -1 and probs[i] > 0.6:
                    mem = clusterer.all_points_membership_vectors_[i]
                    best = np.argmax(mem)
                    if mem[best] > 0.6:
                        labels[i] = best

        actor_groups = {}
        for i, label in enumerate(labels):
            if label == -1:
                continue
            _, _, _, crop, score = self.all_embeddings[i]
            if label not in actor_groups:
                actor_groups[label] = {
                    "label": int(label),
                    "embeddings": [],
                    "sample_embedding": None,
                    "count": 0,
                    "best_score": -1.0,
                    "avatar_crop": None,
                }
            actor_groups[label]["embeddings"].append(self.all_embeddings[i][0])
            actor_groups[label]["count"] += 1
            if score > actor_groups[label]["best_score"]:
                actor_groups[label]["best_score"] = score
                actor_groups[label]["avatar_crop"] = crop

        for info in actor_groups.values():
            info["sample_embedding"] = np.mean(info["embeddings"], axis=0)

        for g in actor_groups.values():
            g.pop("best_score", None)
            g.pop("embeddings", None)

        return list(actor_groups.values())

    def reset(self):
        self.all_embeddings.clear()
